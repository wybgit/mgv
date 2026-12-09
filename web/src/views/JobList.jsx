import { useEffect, useRef, useState } from "preact/hooks";
import { currentPath, route } from "../store/router.jsx";
import { Search } from "lucide-preact";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Table, TableHeader, TableBody, TableRow } from "@/components/ui/table";

const STATUS_CLS = {
  running: "tag running", completed: "tag ok", failed: "tag fail",
  cancelled: "tag", paused: "tag warn", interrupted: "tag warn", loading: "tag",
};

const STATUS_LABEL = {
  running: "执行中", completed: "执行结束", failed: "任务失败", paused: "已暂停",
  cancelled: "已取消", interrupted: "执行中断",
};
const canDelete = (entry) => ["completed", "failed", "cancelled", "interrupted"].includes(entry.status);

export function JobList() {
  const [loaded, setLoaded] = useState(null);
  const [loadError, setLoadError] = useState(false);
  const [revision, setRevision] = useState(0);
  const [selected, setSelected] = useState(new Set());
  const [deleting, setDeleting] = useState(false);
  const [deleteErrors, setDeleteErrors] = useState([]);
  const [notice, setNotice] = useState("");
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
  const rows = (entries || []).filter((entry) => status === "completed_with_failures"
    ? entry.status === "completed" && entry.failed_cases > 0
    : !status || entry.status === status);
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
      </header>
      <div class="job-list-toolbar">
        <div class="task-search">
          <Search size={16} aria-hidden="true" />
          <Input aria-label="搜索任务" type="search" value={query} disabled={deleting} onInput={(e) => setFilter("q", e.target.value)}
            placeholder="搜索任务名称、完整内容或 ID" />
        </div>
        {(query || status) && <div class="section-actions">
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
      {loaded !== null && <div class="table-scroll">
        <Table className="jobs-table job-list-table">
          <TableHeader>
            <tr>
              <th scope="col" class="job-list-select">
                <input type="checkbox" aria-label="全选当前结果中可删除的任务" checked={allSelected}
                  ref={(checkbox) => { if (checkbox) checkbox.indeterminate = !allSelected && selectedIds.length > 0; }}
                  disabled={deleting || !selectable.length}
                  onChange={(event) => setSelected(new Set(event.target.checked ? selectable : []))} />
              </th>
              <th scope="col">任务</th>
              <th scope="col" class="job-list-state" aria-label="状态">
                <select aria-label="任务状态" value={status} disabled={deleting}
                  onChange={(event) => setFilter("status", event.target.value)}>
                  <option value="">全部状态</option>
                  {Object.entries(STATUS_LABEL).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                  <option value="completed_with_failures">执行结束 · 有失败</option>
                </select>
              </th>
              <th scope="col" class="job-list-count">用例</th>
              <th scope="col" class="job-list-verdict">结论</th>
              <th scope="col" class="job-list-time">时间</th>
            </tr>
          </TableHeader>
          <TableBody>
            {rows.map((entry) => {
              const hasFailures = entry.status === "completed" && entry.failed_cases > 0;
              const date = new Date(entry.created_ts * 1000).toLocaleString();
              const path = "/jobs/" + entry.job_id;
              return <TableRow key={entry.job_id} className="rowlink" data-state={selected.has(entry.job_id) ? "selected" : undefined} onClick={() => route(path)}>
                <td class="job-list-select" onClick={(event) => event.stopPropagation()}>
                  <input type="checkbox" aria-label={"选择任务 " + entry.job_id}
                    title={canDelete(entry) ? "选择任务" : "请先结束当前执行"}
                    checked={selected.has(entry.job_id) && canDelete(entry)} disabled={deleting || !canDelete(entry)}
                    onChange={(event) => toggle(entry.job_id, event.target.checked)} />
                </td>
                <td>
                  <a class="case-name mono" href={path} onClick={(event) => {
                    event.stopPropagation();
                    if (!event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
                      event.preventDefault();
                      route(path);
                    }
                  }}>{entry.job_id}</a>
                  <div class="job-list-description">{entry.prompt}</div>
                  <small class="dim job-list-meta">{date}{entry.verdict ? " · " + entry.verdict : ""}</small>
                </td>
                <td><Badge variant="secondary" className={hasFailures ? "tag warn" : STATUS_CLS[entry.status] || "tag"}>
                  {hasFailures ? "执行结束 · 有失败" : STATUS_LABEL[entry.status] || entry.status}
                </Badge>{entry.active_round && <small class="dim"> 第 {entry.active_round} 轮</small>}</td>
                <td class="mono">{entry.passed_cases}/{entry.total_cases}</td>
                <td class="job-list-verdict">{entry.verdict || "—"}</td>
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
