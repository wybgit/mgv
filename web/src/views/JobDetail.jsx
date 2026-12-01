import { useEffect, useState } from "preact/hooks";
import { job, caseRows, resetJob, loadSnapshot, subscribeEvents, disconnect } from "../store/store.jsx";
import { JobLLMLog } from "../components/LogTerminal.jsx";
import { CaseSupplement } from "../components/CaseSupplement.jsx";
import { route } from "../store/router.jsx";

const OPT_LABEL = {
  do_convert: "模型转换", do_golden: "golden 推理", do_atc: "NPU 编译",
  do_funcsim: "指令仿真", do_analyze: "AI 归因",
};

export function JobDetail({ id }) {
  useEffect(() => {
    let active = true;
    if (job.value.jobId !== id) resetJob(id);
    loadSnapshot(id).then(() => { if (active) subscribeEvents(id); })
      .catch(() => { if (active) subscribeEvents(id); });
    return () => { active = false; disconnect(); };
  }, [id]);

  const j = job.value;
  const rows = caseRows.value;
  const [task, setTask] = useState("");
  const [query, setQuery] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [name, setName] = useState("");
  const [intent, setIntent] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const taskNames = [...new Set(rows.map((c) => c.task || c.name))];
  const visible = rows.filter((c) => (!task || (c.task || c.name) === task)
    && (c.name + " " + c.intent).toLowerCase().includes(query.trim().toLowerCase()));
  const coverage = j.coverage;
  const reportCurrent = coverage && coverage.case_ids.length === rows.length
    && coverage.case_ids.every((id, i) => id === rows[i].caseId);
  const executing = ["running", "paused"].includes(j.status);

  const updatePlan = async (action, body) => {
    setBusy(action);
    setError("");
    try {
      const r = await fetch('/api/jobs/' + id + '/' + action, {
        method: "POST",
        ...(body && { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
      });
      const result = await r.json();
      if (!r.ok) throw new Error(typeof result.detail === "string" ? result.detail : "请检查输入后重试");
      if (action === "tasks") {
        setShowForm(false);
        setName("");
        setIntent("");
        setTask("");
        setQuery("");
      } else if (job.value.jobId === id) {
        job.value = { ...job.value, coverage: result };
      }
    } catch (e) {
      setError(e.message || "操作失败");
    } finally {
      setBusy("");
    }
  };

  const lifecycle = async (op) => {
    await fetch(`/api/jobs/${id}/${op}`, { method: "POST" });
  };
  const del = async () => {
    if (!confirm("删除任务及其全部产物？")) return;
    const r = await fetch(`/api/jobs/${id}`, { method: "DELETE" });
    if (r.ok) route("/");
    else alert(await r.text());
  };

  if (j.status === "loading") return <div class="empty">加载中…</div>;
  if (j.status === "notfound") return <div class="empty">任务不存在</div>;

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
                ? <button class="btn" onClick={() => lifecycle("pause")}>暂停</button>
                : <button class="btn" onClick={() => lifecycle("resume")}>恢复</button>}
              <button class="btn danger" onClick={() => lifecycle("cancel")}>取消</button>
            </>
          )}
          {j.status !== "running" && j.status !== "paused" && (
            <button class="btn danger" onClick={del}>删除</button>
          )}
        </div>
      </header>

      <div class="card job-info">
        <div class="job-info-row">
          <span class="dim">原始需求</span>
          <p class="job-prompt">{j.prompt || "-"}</p>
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
            {j.options?.docker_image && <span class="chip static">镜像 · {j.options.docker_image}</span>}
            {j.options?.soc && <span class="chip static">SoC 记录 · {j.options.soc}</span>}
            {j.options?.retry_budget != null && <span class="chip static">回炉预算: {j.options.retry_budget}</span>}
          </span>
        </div>
      </div>

      <JobLLMLog logs={j.jobLogs} stage="plan" title="任务拆解日志" running={j.planStatus === "running"} />

      <section class="card task-panel">
        <div class="section-actions">
          <h2>任务拆解</h2>
          <div class="head-actions">
            <button type="button" class="btn" disabled={!rows.length || !!busy}
              onClick={() => updatePlan("coverage")}>{busy === "coverage" ? "分析中…" : "分析任务完备度"}</button>
            <button type="button" class="btn primary" disabled={executing || !!busy}
              aria-expanded={showForm} onClick={() => setShowForm(!showForm)}>添加子任务</button>
          </div>
        </div>
        {taskNames.length > 0 && (
          <div class="task-filters" aria-label="按子任务筛选">
            <button type="button" class="btn tiny" aria-pressed={!task} onClick={() => setTask("")}>全部</button>
            {taskNames.map((name) => (
              <button type="button" key={name} class="btn tiny" aria-pressed={task === name}
                onClick={() => setTask(name)}>{name}</button>
            ))}
          </div>
        )}
        {showForm && (
          <form class="task-form" onSubmit={(e) => {
            e.preventDefault();
            updatePlan("tasks", { name: name.trim(), intent: intent.trim() });
          }}>
            <label>子任务名称<input required maxLength={100} value={name} onInput={(e) => setName(e.target.value)} /></label>
            <label>验证目标与参数<textarea required maxLength={4000} rows={3}
              value={intent} onInput={(e) => setIntent(e.target.value)} /></label>
            <button class="btn primary" disabled={!name.trim() || !intent.trim() || executing || !!busy}>
              {busy === "tasks" ? "提交中…" : "添加并执行用例"}
            </button>
          </form>
        )}
        {error && <div class="err" role="alert">{error}</div>}
        {coverage && (
          <div class="coverage-report" aria-live="polite">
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

      <CaseSupplement jobId={id} executing={executing} onApplied={() => { setTask(""); setQuery(""); }} />

      <div class="section-actions case-list-head">
        <h2>用例列表 <span class="dim">{visible.length} / {rows.length}</span></h2>
        <input aria-label="搜索用例" type="search" placeholder="搜索用例名称或验证意图"
          value={query} onInput={(e) => setQuery(e.target.value)} />
      </div>
      <div class="table-scroll">
        <table class="jobs-table case-list">
          <thead>
            <tr>
              <th>用例名称</th><th>所属子任务</th><th>验证意图</th>
            </tr>
          </thead>
          <tbody>
            {visible.map((c) => (
              <CaseRow key={c.caseId} c={c} jobId={j.jobId} />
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

export function JobTabs({ id, active }) {
  const cls = (cur) => "tab-link" + (active === cur ? " active" : "");
  return (
    <nav class="job-tabs">
      <a class={cls("cases")} onClick={() => route(`/jobs/${id}`)}>用例</a>
      <a class={cls("overview")} onClick={() => route(`/jobs/${id}/overview`)}>执行总览</a>
    </nav>
  );
}

function CaseRow({ c, jobId }) {
  const detailUrl = "/jobs/" + jobId + "/cases/" + c.caseId;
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
