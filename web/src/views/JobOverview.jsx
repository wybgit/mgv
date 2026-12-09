import { useEffect, useState } from "preact/hooks";
import { job, caseRows, bigStats, STAGE_LIST } from "../store/store.jsx";
import { JobExecutionFailure, JobPageNotice, JobPagePlaceholder, useJobPage } from "../components/JobPageState.jsx";
import { caseStageStatus, PipelineBar, RUN_STATUS_LABEL, STAGE_LABEL, stageEnabled } from "../components/Pipeline.jsx";
import { JobLLMLog } from "../components/LogTerminal.jsx";
import { JobActionDialog, JobTabs } from "./JobDetail.jsx";
import { currentPath, route } from "../store/router.jsx";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { AlertCircle, GitBranch } from "lucide-preact";

/** 执行结论、实测精度与逐用例结果。 */
export function JobOverview({ id }) {
  const view = useJobPage(id);
  const j = job.value;
  const statusOrder = { failed: 0, running: 1, interrupted: 2, cancelled: 3, pending: 4, passed: 5 };
  const rows = [...caseRows.value].sort((a, b) => (statusOrder[a.status] ?? 6) - (statusOrder[b.status] ?? 6) || a.seq - b.seq);
  const st = bigStats.value;
  const campaign = j.options?.harness;
  const hasRounds = campaign || j.options?.continuous;
  const jobNames = { running: "执行中", paused: "已暂停", completed: "执行结束",
    failed: "任务失败", cancelled: "任务已取消", interrupted: "执行中断" };
  const caseStatuses = ["passed", "failed", "running", "pending", "cancelled", "interrupted"];

  const [requesting, setRequesting] = useState(false);
  const [analysisError, setAnalysisError] = useState("");
  const [showStages, setShowStages] = useState(false);
  const filters = new URLSearchParams(currentPath.value.split("?")[1]);
  const [filtersOpen, setFiltersOpen] = useState(filters.has("scenario") || filters.has("status") || filters.has("stage"));
  const search = filters.get("q") || "";
  const term = search.trim().toLowerCase();
  const scenarioFilter = filters.get("scenario");
  const statusFilter = filters.get("status");
  const stageFilter = filters.get("stage");
  const overviewPath = "/jobs/" + id + "/overview";
  const updateFilters = (next) => {
    const query = next.toString();
    route(overviewPath + (query ? "?" + query : ""), true);
  };
  const setFilter = (key, value) => {
    if (value) filters.set(key, value);
    else filters.delete(key);
    updateFilters(filters);
  };
  const showFailedCases = () => {
    setFilter("status", statusFilter === "failed" ? "" : "failed");
    const heading = document.getElementById("overview-results");
    heading?.focus({ preventScroll: true });
    heading?.scrollIntoView({ block: "start" });
  };
  const resultCasePath = (c, evidenceStage) => {
    const params = new URLSearchParams();
    if (evidenceStage) {
      params.set("attempt", c.attempt);
      params.set("stage", evidenceStage);
    }
    if (filters.size) params.set("results", filters.toString());
    const query = params.toString();
    return casePath(id, c) + (query ? "?" + query : "");
  };
  const scenarios = [...new Set(rows.map((c) => c.scenario || ""))];
  const visible = rows.filter((c) =>
    (!scenarioFilter || scenarioFilter === "scene:" + (c.scenario || ""))
    && (!statusFilter || statusFilter === c.status)
    && (!stageFilter || c.stages?.[stageFilter]?.status === "failed")
    && (!term || [c.name, c.intent].some((value) => value?.toLowerCase().includes(term))));
  const unfinished = rows.filter((c) => c.status === "running" || c.status === "pending").length;
  const stopped = rows.filter((c) => c.status === "cancelled" || c.status === "interrupted").length;
  const completedWithFailures = j.status === "completed" && st.failed > 0;
  const analysisRunning = requesting || j.analyzeStatus === "running";
  const canAnalyze = !["running", "paused"].includes(j.status)
    && rows.some((c) => !["running", "pending"].includes(c.status) && Object.keys(c.stages || {}).length > 0);

  useEffect(() => {
    if (view.state === "ready" && location.hash === "#overview-results") {
      document.getElementById("overview-results")?.scrollIntoView({ block: "start" });
    }
  }, [view.state]);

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

  if (view.state !== "ready") return <JobPagePlaceholder view={view} />;

  return (
    <section class="job-overview">
      <header class="overview-hero">
        <div class="overview-hero-top">
          <div class="overview-hero-info">
            <div class="overview-hero-title">
              <h1>执行总览</h1>
              <Badge variant="secondary" className={"tag " + (j.status === "completed" && !completedWithFailures ? "ok" : j.status === "running" ? "running" : "warn")}>
                {completedWithFailures ? "执行结束 · 有失败" : jobNames[j.status] || j.status}
              </Badge>
            </div>
            <div class="overview-hero-meta">
              <span class="mono">{id}</span>
              {j.options?.soc && <span>{j.options.soc}</span>}
              {j.stats?.duration_s != null && <span>耗时 {fmtDur(j.stats.duration_s)}</span>}
            </div>
          </div>
          <JobTabs id={id} active="overview" />
        </div>
        <div class="overview-metrics">
          <span>{st.total} 个用例</span>
          <span class="overview-metric-pass">{st.passed} 通过</span>
          <span class="overview-metric-fail">{st.failed} 失败</span>
          {unfinished > 0 && <span>{unfinished} 待完成</span>}
          {stopped > 0 && <span>{stopped} 取消或中断</span>}
        </div>
      </header>

      <JobPageNotice view={view} />
      <JobExecutionFailure state={j}>
        <div><button type="button" class="btn" onClick={() => route("/jobs/" + id)}>查看任务与拆解日志</button></div>
      </JobExecutionFailure>

      {j.options?.continuous && ["running", "paused", "interrupted"].includes(j.status)
        && <ContinuousProgress id={id} state={j} reload={view.retry} />}
      <div class="overview-priority">
        <section class="card task-panel verdict overview-verdict" aria-labelledby="overview-verdict">
          <div class="section-actions">
            <h2 id="overview-verdict">AI 归因</h2>
            <button type="button" class="btn" disabled={!canAnalyze || analysisRunning} onClick={runAnalysis}>
              {analysisRunning ? "正在归因…" : j.verdict?.conclusion ? "重新分析" : "运行 AI 归因"}
            </button>
          </div>
          {(analysisError || j.analysisError) && <div class="err" role="alert">{analysisError || j.analysisError}</div>}
          {!j.verdict?.conclusion && !(analysisError || j.analysisError) && <p class="dim" role="status">
            {analysisRunning ? "正在汇总执行证据…" : canAnalyze
              ? j.options?.do_analyze === false ? "自动归因已关闭，可手动运行。" : "尚未生成归因报告。"
              : ["running", "paused"].includes(j.status) ? "等待任务执行结束。" : "暂无可供归因的执行结果。"}
          </p>}
          {j.verdict?.conclusion && (
            <div>
              {j.analyzeStatus !== "passed" && <small class="dim">上一次成功的分析</small>}
              <p class="overview-verdict-conclusion">{j.verdict.conclusion}</p>
              <div class="overview-verdict-actions">
                {j.verdict.scope && <small class="dim">已分析 {j.verdict.scope.reviewed} / {j.verdict.scope.total} 个用例</small>}
                {j.verdict.evidence_count > 0 && <a class="btn tiny"
                  href={"/api/jobs/" + id + "/files?mode=download&path=" + encodeURIComponent(j.verdict.evidence_path)}>
                  下载归因证据（{j.verdict.evidence_count} 项）
                </a>}
              </div>
              {(j.verdict.diagnostics?.length > 0 || j.verdict.findings?.length > 0 || j.verdict.advice) &&
              <details class="overview-verdict-details">
                <summary>查看归因明细与复查动作</summary>
                {j.verdict.diagnostics?.length > 0 && <div>
                  <strong>本地核验</strong>
                  <ul>{j.verdict.diagnostics.map(({ case_id, code, message }) =>
                    <li key={case_id + code + message}>{message}</li>)}</ul>
                </div>}
                {j.verdict.scope && <small class="dim">
                  已分析的失败用例 {j.verdict.scope.reviewed_failed} / {j.verdict.scope.statuses.failed || 0} 个
                </small>}
                {j.verdict.findings?.length > 0 && <ul>
                  {j.verdict.findings.map((finding, index) => <li key={index}>
                    <strong>{STAGE_LABEL[finding.stage] || "阶段待定位"} · {
                      {confirmed: "已确认", suspected: "疑似", insufficient: "证据不足"}[finding.confidence]
                    }</strong>
                    <p>{finding.cause}</p>
                    <small class="dim">{finding.case_ids.join("、")}
                      {finding.evidence_ids.length > 0 && " · 证据 " + finding.evidence_ids.join("、")}</small>
                    <p>复查动作　{finding.next_check}</p>
                  </li>)}
                </ul>}
                {j.verdict.advice && <p class="dim">{j.verdict.advice}</p>}
              </details>}
            </div>
          )}
        </section>
        <PrecisionOverview rows={rows} enabled={stageEnabled("compare", j.options)} />
      </div>
      <div class="overview-workspace">
        <Card as="section" aria-labelledby="overview-results" className="card overview-results">
          <div class="section-actions overview-result-heading">
            <h2 id="overview-results" tabIndex={-1}>用例结果</h2>
            <div class="head-actions">
              <span class="dim" role="status">{visible.length} / {rows.length} 个用例</span>
              {st.failed > 0 && <button type="button" class="btn tiny overview-fail-filter"
                aria-pressed={statusFilter === "failed"}
                onClick={showFailedCases}><AlertCircle size={14} aria-hidden="true" />仅看失败用例</button>}
              <button type="button" class="btn tiny" aria-expanded={filtersOpen}
                onClick={() => setFiltersOpen(!filtersOpen)}>筛选与列</button>
            </div>
          </div>
          <label class="overview-search"><span class="sr-only">搜索用例</span><Input type="search" value={search}
            placeholder="搜索用例名称或验证意图" onInput={(e) => setFilter("q", e.target.value)} /></label>
          {filtersOpen && <div class="overview-filters" aria-label="筛选结果">
            <label>场景<select aria-label="场景" value={scenarioFilter || ""} onChange={(e) => setFilter("scenario", e.target.value)}>
              <option value="">全部场景</option>
              {scenarios.map((scenario) => <option key={scenario} value={"scene:" + scenario}>{scenario || "未关联场景"}</option>)}
            </select></label>
            <label>用例状态<select aria-label="用例状态" value={statusFilter || ""} onChange={(e) => setFilter("status", e.target.value)}>
              <option value="">全部状态</option>
              {caseStatuses.map((status) => <option key={status} value={status}>{RUN_STATUS_LABEL[status]}</option>)}
            </select></label>
            <label>失败阶段<select aria-label="失败阶段" value={stageFilter || ""} onChange={(e) => setFilter("stage", e.target.value)}>
              <option value="">全部阶段</option>
              {STAGE_LIST.map((stage) => <option key={stage} value={stage}>{STAGE_LABEL[stage]}</option>)}
            </select></label>
            <div class="overview-filter-actions">
              <button type="button" class="btn tiny" disabled={!filters.size}
                onClick={() => updateFilters(new URLSearchParams())}>清除筛选</button>
              {rows.length > 0 && <button type="button" class="btn tiny overview-stage-toggle" aria-pressed={showStages}
                onClick={() => setShowStages(!showStages)}>
                <GitBranch size={14} aria-hidden="true" />{showStages ? "收起流水线列" : "显示流水线列"}
              </button>}
            </div>
          </div>}
          <div class="table-scroll">
            <table class={"jobs-table result-grid" + (showStages ? " show-stages" : "")}>
              <thead>
                <tr>
                  <th scope="col">用例</th><th scope="col">状态</th>
                  {STAGE_LIST.map((s) => <th class="result-stage-column" scope="col" key={s}>{STAGE_LABEL[s]}</th>)}
                  <th scope="col">实测精度</th>{hasRounds && <th class="result-detail-column" scope="col">泛化轮次</th>}
                </tr>
              </thead>
              <tbody>
                {visible.map((c) => {
                  const cmp = c.stages?.compare?.summary;
                  const failedStage = STAGE_LIST.find((s) => c.stages?.[s]?.status === "failed");
                  const path = resultCasePath(c);
                  return (
                    <tr key={c.caseId} class="rowlink" onClick={() => route(path)}>
                      <td>
                        <ResultLink path={path}>{c.name}</ResultLink>
                        <div class="result-mobile-summary dim">
                          {hasRounds && c.harnessRound != null && <div>第 {c.harnessRound} 轮</div>}
                        </div>
                      </td>
                      <td>
                        <span class={"tag " + (c.status === "passed" ? "ok" : c.status === "failed" ? "fail" : c.status === "running" ? "running" : "")}>{RUN_STATUS_LABEL[c.status] || c.status}</span>
                        {failedStage && <div class="overview-case-evidence">
                          <ResultLink path={resultCasePath(c, failedStage)}>查看{STAGE_LABEL[failedStage]}证据</ResultLink>
                        </div>}
                      </td>
                      {STAGE_LIST.map((s, index) => {
                        const info = c.stages?.[s];
                        const iSt = caseStageStatus(c.stages, STAGE_LIST, index, j.options);
                        return (
                          <td class="result-stage-column" key={s}>
                            <span class={"cell-dot " + iSt}
                              title={STAGE_LABEL[s] + " · " + (RUN_STATUS_LABEL[iSt] || iSt) + (info?.error ? " — " + info.error : "")}>
                              {iSt === "passed" ? "✓" : iSt === "failed" ? "✗" : iSt === "running" ? "●" : ["skipped", "blocked"].includes(iSt) ? "−" : iSt === "cancelled" ? "取消" : iSt === "interrupted" ? "中断" : "·"}
                            </span>
                          </td>
                        );
                      })}
                      <td><PrecisionSummary compact summary={cmp} state={caseStageStatus(c.stages, STAGE_LIST,
                        STAGE_LIST.indexOf("compare"), j.options)} /></td>
                      {hasRounds && <td class="result-detail-column mono dim">{c.harnessRound ?? "—"}</td>}
                    </tr>
                  );
                })}
                {visible.length === 0 && (
                  <tr><td colSpan={(showStages ? STAGE_LIST.length : 0) + (hasRounds ? 4 : 3)} class="dim">
                    {rows.length ? "没有符合筛选条件的用例" : j.status === "running" ? "拆解中…" : "暂无用例"}</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </Card>

        <details class="card overview-run-details">
          <summary>执行过程与日志</summary>
          <div class="overview-run-content">
            <PipelineBar planStatus={j.planStatus} analyzeStatus={j.analyzeStatus}
              cases={rows} stageList={STAGE_LIST} options={j.options} />
            <JobLLMLog logs={j.jobLogs} stage="analyze" title="AI 归因日志" running={j.analyzeStatus === "running"} />
          </div>
        </details>
      </div>

      {j.options?.continuous && !["running", "paused", "interrupted"].includes(j.status)
        && <ContinuousProgress id={id} state={j} reload={view.retry} />}
      {campaign && <HarnessProgress id={id} state={j} />}
      {j.options?.harness_pair && <PlatformComparison id={id} />}
    </section>
  );
}

const STOP_REASONS = {
  max_cases: "达到用例上限", max_rounds: "达到轮数上限", space_exhausted: "已遍历全部合法组合", cancelled: "用户停止", stop_after_round: "本轮结束后停止",
  round_timeout: "本轮超时，可从已保存的轮次继续", disk_budget: "达到任务产物预算",
};

function ContinuousProgress({ id, state, reload }) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const progress = state.harnessProgress;
  const resume = state.status === "interrupted";
  const action = async () => {
    setPending(true);
    setError("");
    try {
      const response = await fetch("/api/harness/" + id + (resume ? "/resume" : "/stop-after-round"), { method: "POST" });
      if (!response.ok) {
        const result = await response.json().catch(() => ({}));
        throw new Error(typeof result.detail === "string" ? result.detail : "操作失败，请重试");
      }
      reload();
    } catch (e) {
      setError(e.message);
    } finally {
      setPending(false);
    }
  };
  const analysisPath = "analysis/round_" + progress.last_analysis_round + "/verdict.json";
  return <section class="card task-panel">
    <div class="section-actions">
      <h2>持续泛化</h2>
      {(state.status === "running" || resume) && <button class="btn" type="button"
        disabled={pending || (!resume && progress.stop_after_round)} onClick={action}>
        {resume ? "继续中断的泛化" : progress.stop_after_round ? "将于本轮结束后停止" : "本轮结束后停止"}
      </button>}
    </div>
    <p>{progress.active_round ? "正在执行第 " + progress.active_round + " 轮" : "已完成 " + (progress.rounds_completed || 0) + " 轮"}
      {progress.stop_reason && " · " + (STOP_REASONS[progress.stop_reason] || progress.stop_reason)}</p>
    {state.status === "running" && progress.waiting_reason && <p class="dim">{progress.waiting_reason}</p>}
    {progress.last_analysis_round && <a class="btn tiny" href={"/api/jobs/" + id + "/files?mode=download&path=" + encodeURIComponent(analysisPath)}>
      下载第 {progress.last_analysis_round} 轮问题分析
    </a>}
    {error && <p class="err" role="alert">{error}</p>}
  </section>;
}

function HarnessProgress({ id, state }) {
  const [pending, setPending] = useState("");
  const [error, setError] = useState("");
  const [draft, setDraft] = useState(null);
  const [limit, setLimit] = useState(null);
  const [extendOpen, setExtendOpen] = useState(false);
  const campaign = state.options.harness;
  const p = state.harnessProgress;
  const [coverage, setCoverage] = useState(null);
  const [coverageFailed, setCoverageFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    setCoverage(null);
    setCoverageFailed(false);
    fetch("/api/harness/" + id + "/remaining", { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error();
        return response.json();
      })
      .then((result) => { if (!controller.signal.aborted) setCoverage(result); })
      .catch(() => { if (!controller.signal.aborted) setCoverageFailed(true); });
    return () => controller.abort();
  }, [id, campaign, p.planned_cases, state.status]);
  const action = async (operation, payload) => {
    setPending(operation);
    setError("");
    try {
      const result = await fetch("/api/harness/" + id + "/" + operation, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: payload ? JSON.stringify(payload) : undefined,
      });
      if (!result.ok) {
        const { detail } = await result.json();
        throw new Error(typeof detail === "string" ? detail : "无法更新泛化任务");
      }
      if (operation === "extend") {
        setExtendOpen(false);
        setDraft(null);
        setLimit(null);
      }
    } catch (e) {
      setError(e.message);
    } finally {
      setPending("");
    }
  };

  const extend = () => {
    try {
      const sweep = draft === null ? campaign.sweep : JSON.parse(draft);
      void action("extend", { sweep, max_cases: Number(limit ?? Math.max(campaign.max_cases, (p.planned_cases || 0) + 1)) });
    } catch {
      setError("参数规格需要是合法 JSON");
    }
  };

  const metrics = [
    ["已安排 / 合法组合", (p.planned_cases ?? 0) + " / " + (coverage?.legal_cases ?? "—")],
    ["用例预算", campaign.max_cases],
    ["ONNX 准入", p.admitted_cases ?? 0],
    ["GT 通过", p.golden_passed ?? 0],
    ["模型转换通过", state.options.do_atc ? p.atc_passed ?? 0 : "未启用"],
    ["精度通过", state.options.do_funcsim ? p.precision_passed ?? 0 : "未启用"],
    ["双因素覆盖（ONNX）", (p.covered_pairs ?? 0) + " / " + (p.total_pairs ?? "—")],
  ];
  return <section class="card task-panel">
    <div class="section-actions">
      <h2>Conv 泛化进度</h2>
      {state.status === "interrupted" && <button class="btn" type="button" disabled={!!pending} onClick={() => action("resume")}>
        {pending ? "提交中…" : "继续中断的轮次"}
      </button>}
      {state.status === "running" && <button class="btn" type="button" disabled={!!pending || p.stop_after_round}
        onClick={() => action("stop-after-round")}>{p.stop_after_round ? "将于本轮结束后停止" : "本轮结束后停止"}</button>}
    </div>
    <div class="chips">
      {campaign.activation && <span class="chip static">Conv → {campaign.activation}</span>}
      <span class="chip static">{campaign.target ? "目标 " + campaign.target : "本地 ONNX 和 GT"}</span>
      <span class="chip static">{p.active_round ? "第 " + p.active_round + " 轮" : "已完成 " + (p.rounds_completed ?? 0) + " 轮"}</span>
      {p.stop_reason && <span class="chip static">{STOP_REASONS[p.stop_reason] || p.stop_reason}</span>}
    </div>
    <dl class="harness-metrics">
      {metrics.map(([label, amount]) => <div key={label}><dt>{label}</dt><dd>{amount}</dd></div>)}
    </dl>
    {coverageFailed && <p class="dim">暂时无法读取剩余组合。</p>}
    {coverage?.remaining > 0 && <details>
      <summary>未安排的合法组合（{coverage.remaining}）</summary>
      <ul>{coverage.preview.map((item) => <li key={item}>{item}</li>)}</ul>
      {coverage.remaining > coverage.preview.length && <p class="dim">仅预览前 {coverage.preview.length} 个组合。</p>}
    </details>}
    {!!state.options.backend_capabilities?.length && <details>
      <summary>提交时的平台验证证据</summary>
      <ul class="job-reading-region" aria-label="平台验证记录" tabIndex={0}>{state.options.backend_capabilities.map((item) => <li key={item.recipe}>
        {item.capability} · {item.ok ? "通过" : "失败"}{item.error ? " · " + item.error : ""}
      </li>)}</ul>
    </details>}
    {state.status === "completed" && (p.planned_cases || 0) < 128 && <div class="job-action-row">
      {coverage?.remaining > 0 && <button class="btn primary" type="button" disabled={!!pending}
        onClick={() => action("extend", { sweep: campaign.sweep, max_cases: Math.min(128, coverage.legal_cases) })}>
        续测原范围（最多 {Math.min(128 - (p.planned_cases ?? 0), coverage.remaining)} 例）
      </button>}
      <button class="btn" type="button" disabled={!!pending} aria-haspopup="dialog"
        onClick={() => { setError(""); setExtendOpen(true); }}>追加泛化范围</button>
    </div>}
    {extendOpen && <JobActionDialog title="追加泛化范围" onClose={() => setExtendOpen(false)}>
      <form class="task-form" onSubmit={(e) => { e.preventDefault(); extend(); }}>
        <label>追加后的规格 JSON<textarea rows={10} value={draft ?? JSON.stringify(campaign.sweep, null, 2)}
          disabled={!!pending} onInput={(e) => setDraft(e.target.value)} /></label>
        <label>用例总上限<input type="number" min={(p.planned_cases || 0) + 1} max="128" required
          value={limit ?? Math.max(campaign.max_cases, (p.planned_cases || 0) + 1)}
          disabled={!!pending} onInput={(e) => setLimit(e.target.value)} /></label>
        {error && <div class="err" role="alert">{error}</div>}
        <button class="btn primary" type="submit" disabled={!!pending}>
          {pending === "extend" ? "正在提交…" : "执行新增组合"}
        </button>
      </form>
    </JobActionDialog>}
    {error && !extendOpen && <div class="err" role="alert">{error}</div>}
  </section>;
}

const PAIR_STATUS = { passed: "通过", failed: "失败", running: "执行中", pending: "等待",
  interrupted: "已中断", cancelled: "已取消", completed: "执行结束", paused: "已暂停" };

function PlatformComparison({ id }) {
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    let timer;
    async function refresh() {
      try {
        const response = await fetch("/api/harness/" + id + "/comparison", { signal: controller.signal });
        if (!response.ok) throw new Error();
        const result = await response.json();
        if (!controller.signal.aborted) {
          setData(result);
          setFailed(false);
        }
      } catch {
        if (!controller.signal.aborted) setFailed(true);
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(refresh, 3500);
      }
    }
    void refresh();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [id]);

  return <section class="card task-panel platform-comparison">
    <h2>执行平台结果对照</h2>
    {!data && !failed && <p role="status">正在加载平台结果…</p>}
    {failed && <p role="status">暂时无法刷新双平台结果，正在重试。</p>}
    {data && <div class="table-scroll">
      <table class="jobs-table">
        <thead><tr><th scope="col">用例与输入一致性</th>{data.targets.map((soc) => {
          const platform = data.platforms[soc];
          return <th scope="col" key={soc}>
            {platform ? <ResultLink path={"/jobs/" + platform.job_id + "/overview"}>{soc}</ResultLink> : soc}
            {platform && <div class="dim">{PAIR_STATUS[platform.status]} · {platform.image_id.slice(0, 19)}</div>}
          </th>;
        })}</tr></thead>
        <tbody>
          {data.rows.map(({ name, results }) => {
            const evidence = data.targets.map((soc) => results[soc]);
            const verified = evidence.every((item) => item?.model_sha256 && Object.keys(item.inputs_sha256 || {}).length);
            const fingerprints = verified && new Set(evidence.map((item) =>
              JSON.stringify([item.model_sha256, Object.entries(item.inputs_sha256).sort()])));
            const identity = fingerprints ? fingerprints.size === 1 ? "模型与输入一致" : "模型或输入不同" : "缺少部分平台的指纹";
            return <tr key={name}>
              <th scope="row">{name}<div class={verified && identity !== "模型与输入一致" ? "err" : "dim"}>{identity}</div></th>
              {data.targets.map((soc) => {
                const item = results[soc];
                if (!item) return <td key={soc}>{data.platforms[soc] ? "尚未安排" : "任务不可用"}</td>;
                const stage = item.failed_stage;
                const link = "/jobs/" + item.job_id + "/cases/" + item.case_id + "?attempt=" + item.attempt
                  + (stage ? "&stage=" + stage : "");
                return <td key={soc}>
                  <ResultLink path={link}>{PAIR_STATUS[item.status]}{stage && " · " + STAGE_LABEL[stage]}</ResultLink>
                  {item.observed_soc && <div class="dim">实际 {item.observed_soc}</div>}
                  <PrecisionSummary summary={item.compare} />
                </td>;
              })}
            </tr>;
          })}
          {!data.rows.length && <tr><td colSpan={data.targets.length + 1} class="dim">等待生成首批用例</td></tr>}
        </tbody>
      </table>
    </div>}
  </section>;
}

function casePath(jobId, c) {
  return "/jobs/" + jobId + "/cases/" + c.caseId;
}

function ResultLink({ path, children }) {
  return <a class="case-name" href={path} onClick={(event) => {
    event.stopPropagation();
    if (!event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
      event.preventDefault();
      route(path);
    }
  }}>{children}</a>;
}

const precisionNumber = (value) => Number.isFinite(value) ? Number(value.toPrecision(6)).toString() : "—";

function PrecisionOverview({ rows, enabled }) {
  const measured = rows.map((row) => row.stages?.compare?.summary)
    .filter((summary) => Number.isFinite(summary?.cosine) || Number.isFinite(summary?.max_abs));
  const cosines = measured.map((summary) => summary.cosine).filter(Number.isFinite);
  const errors = measured.map((summary) => summary.max_abs).filter(Number.isFinite);
  const tails = measured.map((summary) => summary.p95_abs).filter(Number.isFinite);
  const sameLimit = (get) => {
    const values = new Set(measured.map(get));
    return values.size > 1 ? "按用例设置" : ([...values][0] ?? "未设置");
  };
  const cosineLimit = sameLimit((item) => item.threshold);
  const absLimit = sameLimit((item) => item.precision_policy?.default?.atol);
  const relLimit = sameLimit((item) => item.precision_policy?.default?.rtol);
  const overrides = measured.some((item) => Object.keys(item.precision_policy?.outputs || {}).length > 0);
  return <section class="card overview-precision" aria-labelledby="overview-precision">
    <div class="section-actions">
      <h2 id="overview-precision">实测精度</h2>
      {measured.length > 0 && <span class="dim">{measured.length} / {rows.length} 个用例有实测值</span>}
    </div>
    {!measured.length ? <p class="dim">{enabled ? "暂无可用的精度测量值。" : "本任务未启用精度比对。"}</p> : <>
      <dl class="overview-precision-values">
        <div><dt>最低余弦相似度</dt><dd>{cosines.length ? Math.min(...cosines).toFixed(6) : "—"}</dd></div>
        <div><dt>最大绝对误差</dt><dd>{errors.length ? precisionNumber(Math.max(...errors)) : "—"}</dd></div>
        <div><dt>最高 P95 绝对误差</dt><dd>{tails.length ? precisionNumber(Math.max(...tails)) : "—"}</dd></div>
      </dl>
      <dl class="overview-precision-limits">
        <div><dt>余弦门限</dt><dd>{cosineLimit}</dd></div>
        <div><dt>绝对容差</dt><dd>{absLimit}</dd></div>
        <div><dt>相对容差</dt><dd>{relLimit}</dd></div>
      </dl>
      {overrides && <small class="dim">展示默认门限，部分输出有单独配置。</small>}
    </>}
  </section>;
}

function PrecisionSummary({ summary, state, compact }) {
  if (!summary) return <small class="dim">{state === "failed" ? "比对失败，暂无实测值" : RUN_STATUS_LABEL[state] || "未测量"}</small>;
  const policy = summary.precision_policy;
  const limits = policy?.default;
  const overridden = Object.keys(policy?.outputs || {}).length > 0;
  const details = <>
    {summary.p95_abs != null && <small class="dim">P95 绝对误差 {precisionNumber(summary.p95_abs)}</small>}
    {summary.outputs != null && <span>{summary.outputs} / {summary.expected_outputs ?? "—"} 输出</span>}
    {summary.threshold != null && <small class="dim">{overridden ? "默认余弦门限 " : "余弦门限 "}{summary.threshold}</small>}
    {limits?.atol != null && <small class="dim">绝对容差 {limits.atol}</small>}
    {limits?.rtol != null && <small class="dim">相对容差 {limits.rtol}</small>}
    {overridden && <small class="dim">含逐输出配置</small>}
    {summary.simulator_shape_verified && <small class="dim">已核验仿真维度</small>}
  </>;
  return <div class="precision-summary">
    {summary.cosine != null && <span class="mono">余弦 {summary.cosine.toFixed(6)}</span>}
    {summary.max_abs != null && <span class="mono">最大绝对误差 {precisionNumber(summary.max_abs)}</span>}
    {compact ? <details class="overview-precision-row-details" onClick={(event) => event.stopPropagation()}>
      <summary>门限与输出</summary>
      <div class="precision-summary">{details}</div>
    </details> : details}
  </div>;
}

function fmtDur(s) {
  if (s < 60) return `${Math.round(s)}s`;
  if (s < 3600) return `${Math.round(s / 60)}m`;
  return `${(s / 3600).toFixed(1)}h`;
}
