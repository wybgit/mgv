import { useLayoutEffect, useRef, useState } from "preact/hooks";
import { job, caseRows } from "../store/store.jsx";
import { JobExecutionFailure, JobPageNotice, JobPagePlaceholder, useJobPage } from "../components/JobPageState.jsx";
import { JobLLMLog } from "../components/LogTerminal.jsx";
import { CaseSupplement } from "../components/CaseSupplement.jsx";
import { GitCaseDialog, projectLink } from "../components/GitCaseDialog.jsx";
import { PlanReview } from "../components/PlanReview.jsx";
import { currentPath, route } from "../store/router.jsx";
import { Card } from "@/components/ui/card";
import "./JobPages.css";

const OPT_LABEL = {
  do_convert: "生成 ONNX", do_golden: "golden 推理", do_atc: "模型转换",
  do_funcsim: "指令仿真", do_analyze: "AI 归因",
};

export function JobDetail({ id }) {
  const view = useJobPage(id);
  const j = job.value;
  const rows = caseRows.value;
  const campaign = j.options?.harness;
  const filters = new URLSearchParams(currentPath.value.split("?")[1]);
  const task = filters.get("task") || "";
  const query = filters.get("q") || "";
  const taskPath = "/jobs/" + id;
  const setFilter = (key, value) => {
    if (value) filters.set(key, value);
    else filters.delete(key);
    route(taskPath + (filters.size ? "?" + filters : ""), true);
  };
  const [busy, setBusy] = useState(false);
  const [control, setControl] = useState("");
  const [notice, setNotice] = useState("");
  const [revision, setRevision] = useState("");
  const [reviseOpen, setReviseOpen] = useState(false);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [selectingUpload, setSelectingUpload] = useState(false);
  const [selectedForGit, setSelectedForGit] = useState(new Set());
  const [error, setError] = useState("");
  const taskNames = [...new Set(rows.map((c) => c.task || c.name))];
  const visible = rows.filter((c) => (!task || (c.task || c.name) === task)
    && (c.name + " " + c.intent).toLowerCase().includes(query.trim().toLowerCase()));
  const uploadCases = rows.filter((row) => selectedForGit.has(row.caseId));
  const gitUpload = j.options?.git_upload;
  const executing = ["running", "paused"].includes(j.status);
  const canUpload = !executing && j.analyzeStatus !== "running" && rows.length > 0;
  const changeUploadSelection = (items, checked) => setSelectedForGit((previous) => {
    const next = new Set(previous);
    for (const row of items) {
      if (checked) next.add(row.caseId);
      else next.delete(row.caseId);
    }
    return next;
  });
  const coverage = j.coverage;
  const reportCurrent = coverage && coverage.case_ids.length === rows.length
    && coverage.case_ids.every((id, i) => id === rows[i].caseId);
  const reviewing = j.status === "review";
  const resumeContinuous = j.options?.continuous && j.status === "interrupted";
  const canResubmit = !campaign && !j.options?.model_source
    && ["completed", "failed", "cancelled", "interrupted", "review"].includes(j.status);

  const analyzeCoverage = async () => {
    setBusy(true);
    setError("");
    try {
      const r = await fetch("/api/jobs/" + id + "/coverage", { method: "POST" });
      const result = await r.json();
      if (!r.ok) throw new Error(typeof result.detail === "string" ? result.detail : "完备度分析失败");
      if (job.value.jobId === id) job.value = { ...job.value, coverage: result };
    } catch (e) {
      setError(e.message || "操作失败");
    } finally {
      setBusy(false);
    }
  };

  const lifecycle = async (op) => {
    setControl(op);
    setError("");
    setNotice("");
    try {
      const resubmit = op === "resubmit";
      const path = op === "git-run" ? "/api/git-cases/jobs/" + id + "/run" : "/api/jobs/" + id + "/" + op;
      const r = await fetch(path, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: resubmit ? JSON.stringify({ prompt: revision.trim() }) : undefined,
      });
      const result = await r.json();
      if (!r.ok) throw new Error(typeof result.detail === "string" ? result.detail : "任务操作失败");
      if (resubmit) route("/jobs/" + result.job_id);
      else setNotice(result.message || "已受理");
    } catch (e) {
      setError(e.message);
    } finally {
      setControl("");
    }
  };
  const del = async () => {
    if (!confirm("删除任务及其全部产物？")) return;
    setControl("delete");
    setError("");
    try {
      const r = await fetch("/api/jobs/" + encodeURIComponent(id), { method: "DELETE" });
      if (!r.ok) {
        const result = await r.json().catch(() => ({}));
        throw new Error(typeof result.detail === "string" ? result.detail : "删除任务失败");
      }
      if (job.value.jobId === id && location.pathname === "/jobs/" + id) route("/");
    } catch (e) {
      setError(e.message || "删除任务失败，请重试");
    } finally {
      setControl("");
    }
  };

  if (view.state !== "ready") return <JobPagePlaceholder view={view} />;

  return (
    <section class="job-detail">
      <header class="page-head">
        <h1 class="mono">{j.jobId}</h1>
        <JobTabs id={id} active="cases" />
        <div class="head-actions">
          <span class={"tag " + (j.status === "completed" ? "ok" : j.status === "running" ? "running" : "warn")}>
            {reviewing ? "待确认计划" : ({ready:"待执行", completed:"执行结束", failed:"任务失败", running:"执行中", paused:"已暂停", cancelled:"已取消", interrupted:"已中断", pending:"排队中"})[j.status] || j.status}
          </span>
          {!executing && j.options?.case_archive && rows.some((row) => ["pending", "interrupted"].includes(row.status)) &&
            <button type="button" class="btn primary" disabled={!!control} onClick={() => lifecycle("git-run")}>执行恢复用例</button>}
          {(j.status === "running" || j.status === "paused") && (
            <>
              {j.status === "running"
                ? <button class="btn" disabled={!!control} onClick={() => lifecycle("pause")}>暂停</button>
                : <button class="btn" disabled={!!control} onClick={() => lifecycle("resume")}>恢复</button>}
              <button class="btn danger" disabled={!!control} onClick={() => lifecycle("cancel")}>{j.options?.continuous ? "立即停止泛化" : "取消"}</button>
            </>
          )}
          {j.status !== "running" && j.status !== "paused" && (
            <button type="button" class="btn danger" onClick={del} disabled={!!control}>
              {control === "delete" ? "正在删除…" : "删除"}
            </button>
          )}
        </div>
      </header>
      {uploadOpen && <GitCaseDialog jobId={id} cases={uploadCases} onClose={() => setUploadOpen(false)} />}

      <JobPageNotice view={view} />
      <JobExecutionFailure state={j} />

      {notice && <p role="status" class="card msg">{notice}</p>}
      <Card className="card job-info gap-0">
        {j.options?.case_archive && <div class="job-info-row">
          <span class="dim">Git 来源</span>
          <span class="git-destination mono">{j.options.case_archive.project} / {j.options.case_archive.source_job_id}
            {" · " + j.options.case_archive.branch}
            {" · " + (j.options.case_archive.use_archived_environment ? "沿用归档参数" : "使用本地设置")}</span>
        </div>}
        {gitUpload && <div class="job-info-row">
          <span class="dim">最近上传</span>
          <span class="git-destination mono">{gitUpload.branch} · {gitUpload.commit.slice(0, 8)} · {gitUpload.path}
            {projectLink(gitUpload) && <> · <a href={projectLink(gitUpload)} target="_blank" rel="noreferrer">打开仓库工程</a></>}
          </span>
        </div>}
        <div class="job-info-row">
          <span class="dim">原始需求</span>
          <div class="job-prompt">{j.prompt || "-"}</div>
          {canResubmit && <div><button type="button" class="btn" aria-haspopup="dialog" disabled={!!control}
            onClick={() => { setRevision(j.prompt || ""); setError(""); setReviseOpen(true); }}>修改需求并再次提交</button></div>}
          {j.options?.parent_job_id && <a class="case-name" href={"/jobs/" + j.options.parent_job_id}>原任务</a>}
        </div>
        <div class="job-info-row">
          <span class="dim">拆解结果</span>
          <span class="chips small">
            <span class="chip static">{reviewing ? "计划已生成，等待确认" : `${taskNames.length} 个子任务 · ${rows.length} 个用例`}</span>
            <span class="chip static link" onClick={() => route(`/jobs/${id}/overview`)}>执行总览 →</span>
            {Object.entries(j.options || {}).filter(([k, v]) => k.startsWith("do_") && !v).map(([k]) => (
              <span class="chip static" key={k}>{OPT_LABEL[k] || k} 已跳过</span>
            ))}
            {j.options?.use_knowledge_base && !j.options?.scenarios?.length && <span class="chip static">
              {j.options.knowledge_selection === "failed" ? "知识库匹配失败" :
                j.options.knowledge_selection === "no_match" ? "知识库无适用测试点" : "等待知识库匹配"}
            </span>}
            {j.options?.scenarios?.map((scenario) => <span class="chip static" key={scenario.id}>
              {scenario.name}{scenario.selected_points?.length ? " · 测试点 " + scenario.selected_points.join("、") : ""}
            </span>)}
            {j.options?.docker_image && (!campaign || j.options.do_atc) && <span class="chip static">镜像 · {j.options.docker_image}</span>}
            {j.options?.soc && (!campaign || j.options.do_atc) && <span class="chip static">SoC 记录 · {j.options.soc}</span>}
            {!campaign && j.options?.retry_budget != null && <span class="chip static">自动修复上限 · {j.options.retry_budget} 次/用例</span>}
          </span>
        </div>
      </Card>

      {!campaign && <JobLLMLog logs={j.jobLogs} stage="plan" title="任务拆解日志" running={j.planStatus === "running"} />}
      {reviewing && <PlanReview jobId={id} />}
      {reviewing && error && !reviseOpen && <p class="err" role="alert">{error}</p>}

      {!reviewing && <section class="card task-panel">
        <div class="section-actions">
          <h2>任务拆解</h2>
          {!campaign && <div class="head-actions">
            <button type="button" class="btn" disabled={!rows.length || !!busy}
              onClick={analyzeCoverage}>{busy ? "分析中…" : "分析任务完备度"}</button>
          </div>}
        </div>
        {taskNames.length > 0 && (
          <div class="task-filters" aria-label="按子任务筛选">
            <button type="button" class="btn tiny" aria-pressed={!task} onClick={() => setFilter("task", "")}>全部</button>
            {taskNames.map((name) => (
              <button type="button" key={name} class="btn tiny" aria-pressed={task === name}
                onClick={() => setFilter("task", name)}>{name}</button>
            ))}
          </div>
        )}
        {error && !reviseOpen && <div class="err" role="alert">{error}</div>}
        {coverage && (
          <div class="coverage-report job-reading-region" role="region" aria-label="任务完备度报告" aria-live="polite" tabIndex={0}>
            <strong>任务完备度</strong>
            <p>{reportCurrent ? coverage.summary : "用例清单已更新，请重新分析完备度。"}</p>
            {reportCurrent && [
              ["已覆盖", coverage.covered], ["覆盖缺口", coverage.gaps], ["建议补充", coverage.suggestions],
            ].map(([label, items]) => (
              <div key={label}>
                <b>{label}</b>
                {items.length > 0 ? <ul>{items.map((item, i) => <li key={i}>{item}</li>)}</ul> : <p class="dim">无</p>}
              </div>
            ))}
          </div>
        )}
      </section>}

      {resumeContinuous && <section class="card task-panel">
        <p>持续泛化已中断，可在执行总览继续当前轮次。</p>
        <div><button type="button" class="btn" onClick={() => route(taskPath + "/overview")}>前往执行总览</button></div>
      </section>}
      {!reviewing && !campaign && !j.options?.model_source && !resumeContinuous && <CaseSupplement jobId={id} scenarios={j.options?.scenarios || []} executing={executing || j.analyzeStatus === "running"} onApplied={() => route(taskPath, true)} />}

      {reviseOpen && <JobActionDialog title="修改原始需求" onClose={() => setReviseOpen(false)}>
        <form class="task-form" onSubmit={(e) => { e.preventDefault(); void lifecycle("resubmit"); }}>
          <label>原始需求<textarea rows={8} required maxLength={12000} value={revision} disabled={!!control}
            onInput={(e) => setRevision(e.target.value)} /></label>
          <p class="dim">使用修改后的需求和原任务配置提交，保留原任务的结果。</p>
          {error && <div class="err" role="alert">{error}</div>}
          <button type="submit" class="btn primary" disabled={!!control || !revision.trim()}>
            {control === "resubmit" ? "正在提交…" : "再次提交"}
          </button>
        </form>
      </JobActionDialog>}
      {!reviewing && <><div class="section-actions case-list-head">
        <h2>用例列表 <span class="dim">{visible.length} / {rows.length}</span></h2>
        <div class="head-actions">
          <input aria-label="搜索用例" type="search" placeholder="搜索用例名称或验证意图"
            value={query} onInput={(e) => setFilter("q", e.target.value)} />
          {canUpload && !selectingUpload && <button type="button" class="btn" onClick={() => setSelectingUpload(true)}>
            上传用例到 Git
          </button>}
          {canUpload && selectingUpload && <>
            <button type="button" class="btn primary" aria-haspopup="dialog" disabled={!uploadCases.length}
              onClick={() => setUploadOpen(true)}>上传所选用例（{uploadCases.length}）</button>
            <button type="button" class="btn" onClick={() => { setSelectingUpload(false); setSelectedForGit(new Set()); }}>取消选择</button>
          </>}
        </div>
      </div>
      <div class="table-scroll case-list-frame">
        <table class="jobs-table case-list" aria-label="用例列表" role="table">
          <thead>
            <tr>
              {canUpload && selectingUpload && <th class="case-git-select" scope="col">
                <input type="checkbox" aria-label="全选当前用例" disabled={!visible.length}
                  checked={visible.length > 0 && visible.every((row) => selectedForGit.has(row.caseId))}
                  onChange={(e) => changeUploadSelection(visible, e.target.checked)} />
              </th>}
              <th scope="col" class="case-list-name">用例名称</th><th scope="col" class="case-list-group">所属子任务</th><th scope="col">验证意图</th>
            </tr>
          </thead>
          <tbody>
            {visible.map((c) => (
              <CaseRow key={c.caseId} c={c} base={taskPath} filters={filters}
                select={canUpload && selectingUpload ? (checked) => changeUploadSelection([c], checked) : null}
                selected={selectedForGit.has(c.caseId)} />
            ))}
            {visible.length === 0 && (
              <tr><td colSpan={canUpload && selectingUpload ? 4 : 3} class="dim">{rows.length ? "没有匹配的用例" : executing ? "正在拆解任务…" : "暂无用例"}</td></tr>
            )}
          </tbody>
        </table>
      </div></>}
    </section>
  );
}

export function JobActionDialog({ title, children, onClose }) {
  const ref = useRef(null);
  useLayoutEffect(() => { ref.current.showModal(); }, []);

  return <dialog ref={ref} class="job-action-dialog" aria-labelledby="job-action-title" onClose={onClose}>
    <header>
      <h2 id="job-action-title">{title}</h2>
      <button type="button" class="btn" aria-label={"关闭" + title} onClick={() => ref.current.close()}>关闭</button>
    </header>
    <div class="job-action-body">{children}</div>
  </dialog>;
}

export function JobTabs({ id, active }) {
  const base = "/jobs/" + id;
  return (
    <nav class="job-tabs" aria-label="任务视图">
      {[["cases", "用例", base], ["overview", "执行总览", base + "/overview"],
        ["run", "运行过程", base + "/run"], ["artifacts", "产物", base + "/artifacts"]].map(([key, label, href]) => (
        <a key={key} href={href} class={"tab-link" + (active === key ? " active" : "")}
          aria-current={active === key ? "page" : undefined} onClick={(e) => {
            if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
            e.preventDefault();
            route(href);
          }}>{label}</a>
      ))}
    </nav>
  );
}

function CaseRow({ c, base, filters, select, selected }) {
  const params = filters.size ? "?" + new URLSearchParams({ list: filters.toString() }) : "";
  const detailUrl = base + "/cases/" + c.caseId + params;
  return (
    <tr>
      {select && <td class="case-git-select"><input type="checkbox" aria-label={`选择用例 ${c.name}`}
        checked={selected} onChange={(e) => select(e.target.checked)} /></td>}
      <td class="case-list-name"><a class="case-name" href={detailUrl} onClick={(e) => {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        route(detailUrl);
      }}>{c.name}</a></td>
      <td class="case-list-task"><small class="table-narrow-label">子任务</small>{c.task || "—"}</td>
      <td class="case-list-intent">{c.intent}</td>
    </tr>
  );
}
