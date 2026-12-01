import { useEffect, useState } from "preact/hooks";
import { job, caseRows, bigStats, STAGE_LIST, resetJob, loadSnapshot, subscribeEvents, disconnect } from "../store/store.jsx";
import { PipelineBar, stageEnabled } from "../components/Pipeline.jsx";
import { JobLLMLog } from "../components/LogTerminal.jsx";
import { JobTabs } from "./JobDetail.jsx";
import { route } from "../store/router.jsx";

/** 执行总览：任务级执行情况（管线、汇总大数字、AI 结论）+ 结果网格。 */
export function JobOverview({ id }) {
  useEffect(() => {
    let active = true;
    if (job.value.jobId !== id) resetJob(id);
    loadSnapshot(id).then(() => { if (active) subscribeEvents(id); })
      .catch(() => { if (active) subscribeEvents(id); });
    return () => { active = false; disconnect(); };
  }, [id]);

  const j = job.value;
  const statusOrder = { failed: 0, running: 1, interrupted: 2, cancelled: 3, pending: 4, passed: 5 };
  const rows = [...caseRows.value].sort((a, b) => (statusOrder[a.status] ?? 6) - (statusOrder[b.status] ?? 6) || a.seq - b.seq);
  const st = bigStats.value;
  const jobNames = { running: "执行中", paused: "已暂停", completed: "执行结束",
    failed: "任务失败", cancelled: "任务已取消", interrupted: "执行中断" };
  const caseNames = { passed: "通过", failed: "失败", running: "执行中",
    pending: "等待", cancelled: "已取消", interrupted: "已中断" };

  const [requesting, setRequesting] = useState(false);
  const [analysisError, setAnalysisError] = useState("");
  const analysisRunning = requesting || j.analyzeStatus === "running";
  const canAnalyze = !["running", "paused"].includes(j.status)
    && rows.some((c) => !["running", "pending"].includes(c.status) && Object.keys(c.stages || {}).length > 0);

  const runAnalysis = async () => {
    setRequesting(true);
    setAnalysisError("");
    try {
      const r = await fetch("/api/jobs/" + id + "/analysis", { method: "POST" });
      if (!r.ok) {
        const body = await r.json();
        throw new Error(typeof body.detail === "string" ? body.detail : "未能启动 AI 归因");
      }
      if (job.value.jobId === id && !["running", "passed", "failed"].includes(job.value.analyzeStatus)) {
        job.value = { ...job.value, analyzeStatus: "running" };
      }
    } catch (e) {
      setAnalysisError(e.message);
    } finally {
      setRequesting(false);
    }
  };

  if (j.status === "loading") return <div class="empty">加载中…</div>;
  if (j.status === "notfound") return <div class="empty">任务不存在</div>;

  return (
    <section class="job-overview">
      <header class="page-head">
        <h1 class="mono">{id}</h1>
        <JobTabs id={id} active="overview" />
        <div class="head-actions">
          <span class={"tag " + (j.status === "completed" ? "ok" : j.status === "running" ? "running" : "warn")}>
            {jobNames[j.status] || j.status}
          </span>
        </div>
      </header>

      <PipelineBar
        planStatus={j.planStatus} analyzeStatus={j.analyzeStatus}
        cases={rows} stageList={STAGE_LIST} options={j.options} />

      <div class="big-stats">
        <div class="big"><b>{st.total}</b><span>用例数</span></div>
        <div class="big"><b>{st.passed}</b><span>通过</span></div>
        <div class="big"><b>{st.failed}</b><span>失败</span></div>
        {rows.some((c) => c.status === "cancelled" || c.status === "interrupted") &&
          <div class="big"><b>{rows.filter((c) => c.status === "cancelled" || c.status === "interrupted").length}</b><span>取消或中断</span></div>}
        <div class="big"><b>{st.rate}%</b><span>通过率</span></div>
        <div class="big"><b>{j.verdict?.category || "-"}</b><span>结论</span></div>
        {j.stats?.duration_s != null && (
          <div class="big"><b>{fmtDur(j.stats.duration_s)}</b><span>总耗时</span></div>
        )}
      </div>

      <section class="card task-panel verdict">
        <div class="section-actions">
          <h2>AI 归因</h2>
          <button type="button" class="btn" disabled={!canAnalyze || analysisRunning} onClick={runAnalysis}>
            {analysisRunning ? "正在归因…" : j.verdict?.conclusion ? "重新分析" : "运行 AI 归因"}
          </button>
        </div>
        <p class="dim">根据已执行阶段、错误和精度结果，给出可能的原因与复查建议。</p>
        {(analysisError || j.analysisError) && <div class="err" role="alert">{analysisError || j.analysisError}</div>}
        {j.verdict?.conclusion && (
          <div>
            {j.analyzeStatus !== "passed" && <small class="dim">上一次成功的分析</small>}
            <p>{j.verdict.conclusion}</p>
            {j.verdict.advice && <p class="dim">{j.verdict.advice}</p>}
          </div>
        )}
      </section>

      <JobLLMLog logs={j.jobLogs} stage="analyze" title="AI 归因日志" running={j.analyzeStatus === "running"} />
      <h2>结果网格</h2>
      <div class="table-scroll">
        <table class="jobs-table result-grid">
          <thead>
            <tr>
              <th>用例</th><th>状态</th>
              {STAGE_LIST.map((s) => <th key={s}>{STAGE_LABEL[s]}</th>)}
              <th>余弦</th><th>轮次</th><th></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((c) => {
              const cmp = c.stages?.compare?.summary || {};
              return (
                <tr key={c.caseId} class="rowlink" onClick={() => route(`/jobs/${id}/cases/${c.caseId}`)}>
                  <td>
                    <b>{c.name}</b>
                    <div class="dim intent one-line">{c.intent}</div>
                  </td>
                  <td><span class={"tag " + (c.status === "passed" ? "ok" : c.status === "failed" ? "fail" : c.status === "running" ? "running" : "")}>{caseNames[c.status] || c.status}</span></td>
                  {STAGE_LIST.map((s) => {
                    const info = c.stages?.[s];
                    const iSt = stageEnabled(s, j.options) ? info?.status || "pending" : "skipped";
                    return (
                      <td key={s}>
                        <span class={"cell-dot " + iSt} title={`${s}: ${iSt}${info?.error ? " — " + info.error : ""}`}>
                          {iSt === "passed" ? "✓" : iSt === "failed" ? "✗" : iSt === "running" ? "●" : iSt === "skipped" ? "−" : iSt === "cancelled" ? "取消" : iSt === "interrupted" ? "中断" : "·"}
                        </span>
                      </td>
                    );
                  })}
                  <td class="mono">{cmp.cosine != null ? cmp.cosine.toFixed(4) : "-"}</td>
                  <td class="mono dim">{(c.attempt ?? 0) + 1}</td>
                  <td class="dim">›</td>
                </tr>
              );
            })}
            {rows.length === 0 && (
              <tr><td colSpan={STAGE_LIST.length + 5} class="dim">拆解中…</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}

const STAGE_LABEL = {
  generate: "生成", ir_check: "IR校验", onnx_build: "转ONNX",
  golden: "golden", atc_compile: "ATC编译", funcsim: "仿真", compare: "比对",
};

function fmtDur(s) {
  if (s < 60) return `${Math.round(s)}s`;
  if (s < 3600) return `${Math.round(s / 60)}m`;
  return `${(s / 3600).toFixed(1)}h`;
}
