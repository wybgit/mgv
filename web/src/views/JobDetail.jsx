import { useLayoutEffect, useRef, useState } from "preact/hooks";
import { job, caseRows } from "../store/store.jsx";
import { JobExecutionFailure, JobPageNotice, JobPagePlaceholder, useJobPage } from "../components/JobPageState.jsx";
import { JobLLMLog } from "../components/LogTerminal.jsx";
import { CaseSupplement } from "../components/CaseSupplement.jsx";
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
  const [error, setError] = useState("");
  const taskNames = [...new Set(rows.map((c) => c.task || c.name))];
  const visible = rows.filter((c) => (!task || (c.task || c.name) === task)
    && (c.name + " " + c.intent).toLowerCase().includes(query.trim().toLowerCase()));
  const coverage = j.coverage;
  const reportCurrent = coverage && coverage.case_ids.length === rows.length
    && coverage.case_ids.every((id, i) => id === rows[i].caseId);
  const executing = ["running", "paused"].includes(j.status);
  const resumeContinuous = j.options?.continuous && j.status === "interrupted";
  const canRevise = !campaign && !j.options?.model_source && ["completed", "failed", "cancelled"].includes(j.status);
  const reviseButton = canRevise && <button type="button" class="btn" aria-haspopup="dialog"
    onClick={() => { setError(""); setReviseOpen(true); }}>重新拆解为新任务</button>;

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
      const revise = op === "revise";
      const r = await fetch("/api/jobs/" + id + "/" + op, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: revise ? JSON.stringify({ prompt: revision.trim() }) : undefined,
      });
      const result = await r.json();
      if (!r.ok) throw new Error(typeof result.detail === "string" ? result.detail : "任务操作失败");
      if (revise) route("/jobs/" + result.job_id);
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
            {j.status}
          </span>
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

      <JobPageNotice view={view} />
      <JobExecutionFailure state={j}>{reviseButton && <div>{reviseButton}</div>}</JobExecutionFailure>

      {notice && <p role="status" class="card msg">{notice}</p>}
      <Card className="card job-info gap-0">
        <div class="job-info-row">
          <span class="dim">原始需求</span>
          <div class="job-prompt">{j.prompt || "-"}</div>
          {j.options?.parent_job_id && <a class="case-name" href={"/jobs/" + j.options.parent_job_id}>原任务</a>}
        </div>
        <div class="job-info-row">
          <span class="dim">拆解结果</span>
          <span class="chips small">
            <span class="chip static">{taskNames.length} 个子任务 · {rows.length} 个用例</span>
            <span class="chip static link" onClick={() => route(`/jobs/${id}/overview`)}>执行总览 →</span>
            {Object.entries(j.options || {}).filter(([k, v]) => k.startsWith("do_") && !v).map(([k]) => (
              <span class="chip static" key={k}>{OPT_LABEL[k] || k} 已跳过</span>
            ))}
            {j.options?.scenarios?.map((scenario) => <span class="chip static" key={scenario.id}>{scenario.name}</span>)}
            {j.options?.docker_image && (!campaign || j.options.do_atc) && <span class="chip static">镜像 · {j.options.docker_image}</span>}
            {j.options?.soc && (!campaign || j.options.do_atc) && <span class="chip static">SoC 记录 · {j.options.soc}</span>}
            {!campaign && j.options?.retry_budget != null && <span class="chip static">自动修复上限 · {j.options.retry_budget} 次/用例</span>}
          </span>
        </div>
      </Card>

      {!campaign && <JobLLMLog logs={j.jobLogs} stage="plan" title="任务拆解日志" running={j.planStatus === "running"} />}

      <section class="card task-panel">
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
      </section>

      {resumeContinuous && <section class="card task-panel">
        <p>持续泛化已中断，可在执行总览继续当前轮次。</p>
        <div><button type="button" class="btn" onClick={() => route(taskPath + "/overview")}>前往执行总览</button></div>
      </section>}
      {!campaign && !j.options?.model_source && !resumeContinuous && <CaseSupplement jobId={id} scenarios={j.options?.scenarios || []} executing={executing || j.analyzeStatus === "running"} onApplied={() => route(taskPath, true)} />}

      {reviseButton && j.status !== "failed" && <div class="job-action-row">{reviseButton}</div>}
      {reviseOpen && <JobActionDialog title="重新拆解为新任务" onClose={() => setReviseOpen(false)}>
        <form class="task-form" onSubmit={(e) => { e.preventDefault(); void lifecycle("revise"); }}>
          <label>重新拆解要求<textarea rows={5} maxLength={12000} value={revision} disabled={!!control}
            onInput={(e) => setRevision(e.target.value)} /></label>
          {error && <div class="err" role="alert">{error}</div>}
          <button type="submit" class="btn primary" disabled={!!control || !revision.trim()}>
            {control === "revise" ? "正在提交…" : "提交重新拆解"}
          </button>
        </form>
      </JobActionDialog>}
      <div class="section-actions case-list-head">
        <h2>用例列表 <span class="dim">{visible.length} / {rows.length}</span></h2>
        <input aria-label="搜索用例" type="search" placeholder="搜索用例名称或验证意图"
          value={query} onInput={(e) => setFilter("q", e.target.value)} />
      </div>
      <div class="table-scroll">
        <table class="jobs-table case-list">
          <thead>
            <tr>
              <th scope="col">用例名称</th><th scope="col">所属子任务</th><th scope="col">验证意图</th>
            </tr>
          </thead>
          <tbody>
            {visible.map((c) => (
              <CaseRow key={c.caseId} c={c} base={taskPath} filters={filters} />
            ))}
            {visible.length === 0 && (
              <tr><td colSpan={3} class="dim">{rows.length ? "没有匹配的用例" : executing ? "正在拆解任务…" : "暂无用例"}</td></tr>
            )}
          </tbody>
        </table>
      </div>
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
      {[["cases", "用例", base], ["overview", "执行总览", base + "/overview"]].map(([key, label, href]) => (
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

function CaseRow({ c, base, filters }) {
  const params = filters.size ? "?" + new URLSearchParams({ list: filters.toString() }) : "";
  const detailUrl = base + "/cases/" + c.caseId + params;
  return (
    <tr>
      <td><a class="case-name" href={detailUrl} onClick={(e) => {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        route(detailUrl);
      }}>{c.name}</a></td>
      <td>{c.task || "—"}</td>
      <td>{c.intent}</td>
    </tr>
  );
}
