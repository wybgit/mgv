import { useEffect, useRef, useState } from "preact/hooks";
import { currentPath, route } from "../store/router.jsx";
import { Search } from "lucide-preact";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Table, TableHeader, TableBody, TableRow } from "@/components/ui/table";
import { GitCaseDialog } from "../components/GitCaseDialog.jsx";

const STATUS_CLS = {
  running: "tag running", completed: "tag ok", failed: "tag fail",
  cancelled: "tag", paused: "tag warn", interrupted: "tag warn", ready: "tag", review: "tag warn", loading: "tag",
};

const STATUS_LABEL = {
  running: "执行中", completed: "执行结束", failed: "任务失败", paused: "已暂停",
  cancelled: "已取消", interrupted: "执行中断", ready: "待执行", review: "待确认计划",
};
const VERDICT_LABEL = {
  pass: "通过", accuracy_issue: "精度异常", generator_issue: "生成异常",
  tool_suspected_defect: "疑似工具异常", mixed: "多类问题",
};
const canDelete = (entry) => ["completed", "failed", "cancelled", "interrupted", "ready", "review"].includes(entry.status);

export function JobList() {
  const [loaded, setLoaded] = useState(null);
  const [loadError, setLoadError] = useState(false);
  const [revision, setRevision] = useState(0);
  const [selected, setSelected] = useState(new Set());
  const [deleting, setDeleting] = useState(false);
  const [deleteErrors, setDeleteErrors] = useState([]);
  const [notice, setNotice] = useState("");
  const [restoreOpen, setRestoreOpen] = useState(false);
  const removed = useRef(new Set());
  const filters = new URLSearchParams(currentPath.value.split("?")[1]);
  const query = filters.get("q") || "";
  const status = filters.get("status") || "";
  const needle = query.trim().toLowerCase();
  const entries = loaded?.query === needle ? loaded.entries : null;
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const url = needle ? "/api/jobs?" + new URLSearchParams({ q: needle }) : "/api/jobs";
    let timer;
    setLoadError(false);

    async function refresh() {
      try {
        const response = await fetch(url, { signal });
        if (!response.ok) throw new Error("任务列表加载失败");
        const rows = await response.json();
        if (!Array.isArray(rows)) throw new Error("任务列表格式错误");
        if (!signal.aborted) {
          setLoaded({ query: needle, entries: rows.filter((row) => !removed.current.has(row.job_id)) });
          setLoadError(false);
        }
      } catch {
        if (!signal.aborted) setLoadError(true);
      } finally {
        if (!signal.aborted) timer = setTimeout(refresh, 5000);
      }
    }
    if (needle) timer = setTimeout(refresh, 180);
    else void refresh();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [needle, revision]);

  const setFilter = (key, value) => {
    setSelected(new Set());
    if (value) filters.set(key, value);
    else filters.delete(key);
    route(filters.size ? "/?" + filters.toString() : "/", true);
  };
  const platform = filters.get("soc") || "";
  const platforms = [...new Set([platform, ...(entries || []).map((item) => item.soc)].filter(Boolean))].sort();
  const candidates = (entries || []).filter((item) => !platform || item.soc === platform);
  const matches = (entry, key) => key === "completed_with_failures"
    ? entry.status === "completed" && entry.failed_cases > 0
    : !key || entry.status === key;
  const rows = candidates.filter((item) => matches(item, status));
  const selectable = rows.filter(canDelete).map((entry) => entry.job_id);
  const selectedIds = selectable.filter((id) => selected.has(id));
  const allSelected = selectable.length > 0 && selectedIds.length === selectable.length;
  const toggle = (id, checked) => setSelected((current) => {
    const next = new Set(current);
    if (checked) next.add(id);
    else next.delete(id);
    return next;
  });
  const deleteSelected = async () => {
    if (deleting || !selectedIds.length || !confirm("删除所选 " + selectedIds.length + " 项任务及其全部产物？")) return;
    setDeleting(true);
    setDeleteErrors([]);
    setNotice("");
    const errors = [];
    const warnings = [];
    const deleted = new Set();
    for (const id of selectedIds) {
      try {
        const response = await fetch("/api/jobs/" + encodeURIComponent(id), { method: "DELETE" });
        const result = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "删除任务失败");
        removed.current.add(id);
        deleted.add(id);
        setLoaded((current) => current && ({ ...current, entries: current.entries.filter((entry) => entry.job_id !== id) }));
        if (result.message && result.message !== "已删除") warnings.push(result.message);
      } catch (error) {
        errors.push(id + " · " + (error.message || "删除任务失败，请重试。"));
      }
    }
    setSelected((current) => new Set([...current].filter((id) => !deleted.has(id))));
    setDeleteErrors(errors);
    if (deleted.size) setNotice(["已删除 " + deleted.size + " 项任务。", ...warnings].join(" "));
    setDeleting(false);
  };
  return (
    <section class="job-list-page">
      <header class="page-head">
        <h1>任务中心</h1>
        <div class="head-actions">
          <button type="button" class="btn" aria-haspopup="dialog" onClick={() => setRestoreOpen(true)}>从 Git 恢复用例</button>
        </div>
      </header>
      {restoreOpen && <GitCaseDialog onClose={() => setRestoreOpen(false)} />}
      <div class="job-list-toolbar">
        <div class="status-shortcuts" role="group" aria-label="快捷筛选">
          {[["", "全部"], ["running", "执行中"], ["review", "待确认计划"], ["completed_with_failures", "有失败用例"], ["failed", "任务失败"]].map(([key, label]) =>
            <button type="button" key={key} disabled={deleting} aria-pressed={status === key}
              onClick={() => setFilter("status", key)}>
              {label}<b>{entries ? candidates.filter((entry) => matches(entry, key)).length : "…"}</b>
            </button>)}
        </div>
        <select class="platform-filter" aria-label="按平台筛选" disabled={deleting} value={platform}
          onChange={(event) => setFilter("soc", event.currentTarget.value)}>
          <option value="">全部平台</option>
          {platforms.map((item) => <option key={item}>{item}</option>)}
        </select>
        <div class="task-search">
          <Search size={16} aria-hidden="true" />
          <Input aria-label="搜索任务" type="search" value={query} disabled={deleting} onInput={(e) => setFilter("q", e.target.value)}
            placeholder="搜索任务名称、完整内容或 ID" />
        </div>
        {(query || status || platform) && <div class="section-actions">
          <Button type="button" variant="outline" size="sm" disabled={deleting} onClick={() => {
            setSelected(new Set());
            route("/", true);
          }}>清除筛选</Button>
        </div>}
      </div>
      {(selectedIds.length > 0 || deleting) && <div class="section-actions">
        <Button type="button" variant="outline" className="btn danger" disabled={deleting} onClick={deleteSelected}>
          {deleting ? "正在删除…" : "删除所选（" + selectedIds.length + "）"}
        </Button>
        <button type="button" class="btn" disabled={deleting} onClick={() => setSelected(new Set())}>取消选择</button>
      </div>}
      {notice && <p class="card msg" role="status">{notice}</p>}
      {!!deleteErrors.length && <div class="card msg err" role="alert">
        <p>{deleteErrors.length} 项任务删除失败</p>
        <ul>{deleteErrors.map((message) => <li key={message}>{message}</li>)}</ul>
      </div>}
      {loadError && <div class="card msg warn section-actions">
        <span role="alert">{entries === null ? "任务列表加载失败，请重试。" : "任务列表刷新失败，当前显示上次加载的数据。"}</span>
        <button type="button" class="btn tiny" onClick={() => setRevision((value) => value + 1)}>重试</button>
      </div>}
      {entries === null && !loadError && <div class="empty" role="status">{needle ? "正在搜索任务…" : "正在加载任务列表…"}</div>}
      {loaded !== null && <div class="table-scroll job-list-frame">
        <Table className="jobs-table job-list-table" aria-label="任务列表" role="table">
          <TableHeader role="rowgroup">
            <tr role="row">
              <th scope="col" class="job-list-select">
                <input type="checkbox" aria-label="全选当前结果中可删除的任务" checked={allSelected}
                  ref={(checkbox) => { if (checkbox) checkbox.indeterminate = !allSelected && selectedIds.length > 0; }}
                  disabled={deleting || !selectable.length}
                  onChange={(event) => setSelected(new Set(event.target.checked ? selectable : []))} />
              </th>
              <th scope="col" class="job-list-task">任务</th>
              <th scope="col" class="job-list-state" aria-label="状态">
                <select aria-label="任务状态" value={status} disabled={deleting}
                  onChange={(event) => setFilter("status", event.target.value)}>
                  <option value="">全部状态</option>
                  {Object.entries(STATUS_LABEL).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                  <option value="completed_with_failures">有失败用例</option>
                </select>
              </th>
              <th scope="col" class="job-list-count">用例通过</th>
              <th scope="col" class="job-list-verdict">结论</th>
              <th scope="col" class="job-list-time">时间</th>
            </tr>
          </TableHeader>
          <TableBody role="rowgroup">
            {rows.map((entry) => {
              const hasFailures = entry.status === "completed" && entry.failed_cases > 0;
              const date = new Date(entry.created_ts * 1000).toLocaleString("zh-CN", {
                year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false,
              });
              const path = "/jobs/" + entry.job_id;
              const overview = path + "/overview";
              const title = entry.prompt?.trim().split("\n")[0] || "未命名任务";
              return <TableRow key={entry.job_id} role="row" className="rowlink" data-state={selected.has(entry.job_id) ? "selected" : undefined} onClick={() => route(path)}>
                <td class="job-list-select" onClick={(event) => event.stopPropagation()}>
                  <input type="checkbox" aria-label={"选择任务 " + entry.job_id}
                    title={canDelete(entry) ? "选择任务" : "请先结束当前执行"}
                    checked={selected.has(entry.job_id) && canDelete(entry)} disabled={deleting || !canDelete(entry)}
                    onChange={(event) => toggle(entry.job_id, event.target.checked)} />
                </td>
                <td class="job-list-task">
                  <a class="case-name job-list-description" href={path} title={title} onClick={(event) => {
                    event.stopPropagation();
                    if (!event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
                      event.preventDefault();
                      route(path);
                    }
                  }}>{title}</a>
                  <div class="job-list-identifiers">
                    {entry.soc && <small class="job-list-platform">{entry.soc}</small>}
                    <a class="job-list-id mono dim" href={path} onClick={(event) => {
                      event.stopPropagation();
                      if (!event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
                        event.preventDefault();
                        route(path);
                      }
                    }}>{entry.job_id}</a>
                  </div>
                  <small class="dim job-list-meta">{date}</small>
                </td>
                <td class="job-list-state"><a class="job-list-status-link" href={overview} onClick={(event) => {
                  event.stopPropagation();
                  if (!event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
                    event.preventDefault();
                    route(overview);
                  }
        }} aria-label={"查看执行总览 " + entry.job_id}><Badge variant="secondary"
                  className={hasFailures ? "tag warn" : STATUS_CLS[entry.status] || "tag"}>
                  {hasFailures ? "有失败" : STATUS_LABEL[entry.status] || entry.status}
                </Badge></a>{entry.active_round && <small class="dim"> 第 {entry.active_round} 轮</small>}</td>
                <td class="job-list-count">
                  <span class="job-list-count-label">通过 </span>
                  <strong class="metric-number">{entry.passed_cases}<span class="dim">/{entry.total_cases}</span></strong>
                  {entry.total_cases > 0 && <span class="case-meter" aria-hidden="true">
                    <i style={{width: 100 * entry.passed_cases / entry.total_cases + "%"}} />
                    <i style={{width: 100 * entry.failed_cases / entry.total_cases + "%"}} />
                  </span>}
                  {entry.failed_cases > 0 && <small class="job-list-failed">{entry.failed_cases} 失败</small>}
                </td>
                <td class="job-list-verdict">{VERDICT_LABEL[entry.verdict] || entry.evidence_summary || "—"}</td>
                <td class="job-list-time mono dim">{date}</td>
              </TableRow>;
            })}
          </TableBody>
        </Table>
      </div>}
      {entries !== null && rows.length === 0 && <div class="empty">{needle || status ? "没有符合筛选条件的任务" : "暂无任务"}</div>}
    </section>
  );
}
