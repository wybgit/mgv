import { useEffect, useRef, useState } from "preact/hooks";
import { job, STAGE_LIST } from "../store/store.jsx";
import { JobPageNotice, JobPagePlaceholder, useJobPage } from "../components/JobPageState.jsx";
import { StageCard } from "../components/StageCard.jsx";
import { caseStageStatus, MiniPipeline, RUN_STATUS_LABEL, STAGE_LABEL } from "../components/Pipeline.jsx";
import { IRGraphView } from "../components/IRGraphView.jsx";
import { FileViewer } from "../components/FileViewer.jsx";
import { route } from "../store/router.jsx";

const STAGE_DESC = {
  generate: "LLM 生成 IR JSON", ir_check: "DSL 结构深校验",
  onnx_build: "从 IR JSON 生成 ONNX", golden: "参考输入生成 + ORT golden 推理",
  atc_compile: "通过 ATC 将 ONNX 转换为离线模型", funcsim: "NPU 指令仿真",
  compare: "golden vs 仿真 精度比对", plan: "任务拆解", analyze: "AI 综合归因",
};

export function CaseDetail({ id, cid, search }) {
  const jump = new URLSearchParams(search);
  const targetAttempt = jump.get("attempt");
  const targetStage = jump.get("stage");
  const resultQuery = new URLSearchParams(jump.get("results") || "").toString();
  const listQuery = new URLSearchParams(jump.get("list") || "").toString();
  const taskPath = "/jobs/" + id + (listQuery ? "?" + listQuery : "");
  const overviewPath = "/jobs/" + id + "/overview" + (resultQuery ? "?" + resultQuery : "") + "#overview-results";
  const view = useJobPage(id);
  const j = job.value;
  const c = j.cases[cid];
  const initialStage = STAGE_LIST.includes(targetStage) ? targetStage : null;
  const [open, setOpen] = useState(initialStage);
  const [jumpTo, setJumpTo] = useState(null);
  const stack = useRef(null);
  useEffect(() => {
    if (!c || !jumpTo) return;
    stack.current?.querySelector('[data-stage="' + jumpTo + '"]')?.scrollIntoView({ block: "start" });
    setJumpTo(null);
  }, [c, jumpTo]);
  const [round, setRound] = useState(/^\d+$/.test(targetAttempt ?? "") ? Number(targetAttempt) : null);
  const [draft, setDraft] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [detail, setDetail] = useState(null);
  const [review, setReview] = useState(null);
  const [alternateTarget, setAlternateTarget] = useState("");
  const [modelFile, setModelFile] = useState(null);
  const selected = c && round != null && (round === c.attempt || Object.hasOwn(c.history, round)) ? round : c?.attempt;
  const previous = c && selected !== c.attempt ? c.history[selected] : null;
  const stages = previous?.stages ?? c?.stages;
  const shownStatus = previous?.status ?? c?.status;
  const evidencePath = "/api/jobs/" + id + "/cases/" + cid + "/attempt-evidence?attempt=" + selected;
  const evidenceReady = ["passed", "failed"].includes(shownStatus);
  useEffect(() => {
    if (!evidenceReady) return;
    const controller = new AbortController();
    fetch(evidencePath, { signal: controller.signal }).then(async (response) => {
      if (!response.ok) throw new Error();
      return response.json();
    }).then((data) => {
      if (!controller.signal.aborted) setDetail({ path: evidencePath, data });
    }).catch(() => {
      if (!controller.signal.aborted) setDetail({ path: evidencePath, error: true });
    });
    return () => controller.abort();
  }, [evidencePath, evidenceReady, c?.analysisRevision, j.status]);

  const rerun = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const r = await fetch("/api/jobs/" + id + "/cases/" + cid + "/rerun", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(j.options?.harness || j.options?.model_source ? {} : { prompt: (draft ?? c.prompt).trim() }),
      });
      if (!r.ok) {
        const { detail } = await r.json();
        throw new Error(typeof detail === "string" ? detail : "请检查 Prompt");
      }
      setDraft(null);
      setRound(null);
      setOpen("generate");
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  if (view.state !== "ready") return <JobPagePlaceholder view={view} />;
  if (!c) return <div class="empty">
    <p>{["running", "paused"].includes(j.status) && !j.caseOrder.length ? "正在生成用例…" : "用例不存在"}</p>
    <button type="button" class="btn" onClick={() => route("/jobs/" + id)}>返回任务</button>
  </div>;

  const logs = c.logs.filter((log) => log.attempt === selected);
  const effOpen = open ?? (STAGE_LIST.find((s) => stages[s]?.status === "failed") || STAGE_LIST[0]);
  const executing = ["running", "paused"].includes(j.status) || j.analyzeStatus === "running";
  const harness = !!j.options?.harness && !!c.harnessRound;
  const continuous = !!j.options?.continuous;
  const resumeContinuous = continuous && j.status === "interrupted";
  const evidence = "cases/" + cid + "/attempt_" + selected + (continuous ? "/continuous-evidence.json" : "/harness-evidence.json");
  const evidenceUrl = "/api/jobs/" + id + "/files?path=" + encodeURIComponent(evidence) + "&mode=download";
  const prepared = j.options?.model_source;
  const currentDetail = evidenceReady && detail?.path === evidencePath ? detail : null;
  const currentReview = review?.path === evidencePath ? review : null;
  const analysis = currentReview?.result || currentDetail?.data?.analysis;
  const analyzeAttempt = async () => {
    setReview({ path: evidencePath, running: true });
    try {
      const response = await fetch(`/api/jobs/${id}/cases/${cid}/analysis?attempt=${selected}`, { method: "POST" });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "分析请求失败");
      setReview({ path: evidencePath, result });
    } catch (error) {
      setReview({ path: evidencePath, result: { status: "failed", error: error.message } });
    }
  };
  const snapshotActions = currentDetail?.data?.original_available;
  const retained = currentDetail?.data?.retained_execution;
  const compared = stages.compare?.summary;
  const simulated = stages.funcsim?.summary;
  const failureStage = STAGE_LIST.find((stage) => stages[stage]?.status === "failed");
  const showOnnxGraph = stages.onnx_build?.status === "passed" && currentDetail?.data?.onnx_graph_available !== false;
  const originalModelAvailable = showOnnxGraph
    && (currentDetail?.data?.onnx_available ?? currentDetail?.data?.original_available) !== false;
  const openModel = () => setModelFile({ path: `cases/${cid}/attempt_${selected}/onnx_build/model.onnx` });
  const contractCheck = stages.onnx_build?.summary?.contract_check;
  const archiveCheck = stages.onnx_build?.summary?.archive_check;
  const failedTensors = Object.entries(currentDetail?.data?.precision?.tensors || {}).filter(([, value]) => value.pass === false);
  const replay = async (action, target) => {
    setBusy(true);
    setError("");
    try {
      const params = new URLSearchParams({ attempt: selected });
      if (target) params.set("target", target);
      const result = await fetch("/api/jobs/" + id + "/cases/" + cid + "/" + action + "?" + params, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: action === "seed" ? JSON.stringify({ description: ("历史 ONNX 验证 · " + c.name).slice(0, 160) }) : undefined,
      });
      const data = await result.json();
      if (!result.ok) throw new Error(data.detail || "无法使用该模型");
      route(data.overview);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  const rounds = Object.keys(c.history).map(Number).sort((a, b) => b - a);
  const targets = currentDetail?.data?.alternate_targets || [];
  const target = targets.includes(alternateTarget) ? alternateTarget : targets[0];
  const reproductionUrl = `/api/jobs/${id}/cases/${cid}/reproduction.zip?attempt=${selected}`;
  const fileLink = (jobId, path) => `/api/jobs/${jobId}/files?path=${encodeURIComponent(path)}`;
  const analysisContent = <div class="case-analysis-content">
    {analysis?.conclusion ? <p>{analysis.conclusion}</p> : analysis?.error ? <p class="err">{analysis.error}</p>
      : <p class="dim">{executing && j.options?.do_analyze ? "等待本次归因结果。" : "本次尝试暂无 AI 结论。"}</p>}
    {analysis?.next_check && <p class="dim">{analysis.next_check}</p>}
    {!!analysis?.references?.length && <div class="head-actions">{analysis.references.map((item) =>
      <a class="btn tiny" key={item.id} href={fileLink(item.job_id, item.path)} target="_blank" rel="noreferrer">
        {item.id} · {item.path.split("/").at(-1)}
      </a>
    )}</div>}
    <button type="button" class="btn tiny" disabled={executing || currentReview?.running} onClick={analyzeAttempt}>
      {currentReview?.running ? "分析中…" : analysis?.conclusion ? "重新分析本次尝试" : "分析本次尝试"}
    </button>
  </div>;
  const reproductionActions = snapshotActions && <div class="case-reproduction">
    {currentDetail.data.reproducible && <button type="button" class="btn" disabled={busy}
      onClick={() => replay("reproduce")}>新建原样复现任务</button>}
    {!!targets.length && <div class="head-actions">
      <select aria-label="跨平台复验目标" value={target} onChange={(e) => setAlternateTarget(e.target.value)}>
        {targets.map((soc) => <option key={soc}>{soc}</option>)}
      </select>
      <button type="button" class="btn" disabled={busy} onClick={() => replay("reproduce", target)}>使用相同输入复验</button>
    </div>}
    {!failureStage && <a class="btn" href={reproductionUrl}>下载复现包</a>}
    <button type="button" class="btn" disabled={busy} onClick={() => replay("seed")}>作为种子验证</button>
  </div>;

  return (
    <section class="case-detail">
      <header class="case-detail-header">
        <div class="head-actions">
          <button type="button" class="btn" onClick={() => route(taskPath)}>← 返回任务</button>
          <button type="button" class="btn" onClick={() => route(overviewPath)}>返回执行总览</button>
          {stages.generate?.status === "passed" && <button type="button" class="btn"
            onClick={() => { setOpen("generate"); setJumpTo("generate"); }}>查看 IR 图</button>}
          {showOnnxGraph && <button type="button" class="btn" onClick={originalModelAvailable ? openModel : () => {
            setOpen("onnx_build"); setJumpTo("onnx_build");
          }}>{originalModelAvailable ? "查看 ONNX 模型" : "查看 ONNX 结构快照"}</button>}
        </div>
        <div class="case-detail-title">
          <h1>{c.name}</h1>
          <span class={"tag " + (shownStatus === "passed" ? "ok" : shownStatus === "failed" ? "fail" : shownStatus === "running" ? "running" : "")}>
            {RUN_STATUS_LABEL[shownStatus] || shownStatus}
          </span>
        </div>
      </header>

      <JobPageNotice view={view} />
      {evidenceReady && !retained && !failureStage && <section class="card task-panel case-result" aria-label="本次执行结果">
        <h2>本次执行结果</h2>
        <div class="case-result-metrics">
          {Number.isFinite(compared?.cosine) && <span>余弦 <strong>{compared.cosine.toFixed(6)}</strong>
            {Number.isFinite(compared.threshold) && " / 门限 " + compared.threshold}</span>}
          {Number.isFinite(compared?.max_abs) && <span>最大绝对误差 <strong>{compared.max_abs.toPrecision(6)}</strong></span>}
          {compared?.expected_outputs != null && <span>已比对输出 <strong>{compared.outputs ?? 0}/{compared.expected_outputs}</strong></span>}
          {!failureStage && !compared && <span class="dim">本次没有精度比对数据。</span>}
        </div>
      </section>}
      {evidenceReady && failureStage && <section class="card task-panel case-result case-failure" aria-label="失败排查">
        <div class="section-actions">
          <h2>失败排查 · {STAGE_LABEL[failureStage]}</h2>
          <button type="button" class="btn tiny" onClick={() => { setOpen(failureStage); setJumpTo(failureStage); }}>
            查看阶段日志和产物
          </button>
        </div>
        {stages[failureStage].error && <p class="err">{stages[failureStage].error}</p>}
        {stages.compare?.status === "failed" && <>
          {stages.funcsim?.status === "passed" && <p>模型转换与仿真已通过。</p>}
          {!!failedTensors.length && <ul>{failedTensors.map(([name, value]) => <li key={name}>
            {name}
            {value.cosine != null && " · 余弦 " + value.cosine.toFixed(6) + "（门限 " + value.threshold + "）"}
            {value.values_over_tolerance != null && " · " + value.values_over_tolerance + " 个元素超限"}
            {value.atol != null && " · 绝对容差 " + value.atol}
            {value.rtol != null && " · 相对容差 " + value.rtol}
            {Number.isFinite(value.max_abs) && " · 最大绝对误差 " + value.max_abs.toPrecision(6)}
          </li>)}</ul>}
        </>}
        <div class="head-actions">
          <a class="btn" href={reproductionUrl}>下载失败复现包</a>
          {(currentDetail?.data?.failure_files || []).map((item) => <a class="btn tiny" key={item.path}
            href={fileLink(id, item.path)} target="_blank" rel="noreferrer">{item.label}</a>)}
        </div>
        <details open={!!analysis?.conclusion}><summary>用例 AI 结论</summary>{analysisContent}</details>
        {reproductionActions}
      </section>}
      {retained && <section class="card task-panel" aria-label="保留的执行结果">
        <div class="section-actions"><h2>保留的执行结果</h2><a class="btn" href={evidenceUrl}>下载执行记录 JSON</a></div>
        <p>此历史用例的 ONNX 和仿真输出已按旧策略清理。以下数据来自本次执行记录。</p>
        <div class="chips small">
          {stages.onnx_build?.status === "passed" && <span class="chip static">ONNX 生成通过</span>}
          {contractCheck?.status === "matched" && <span class="chip static">规格与 ONNX 一致</span>}
          {contractCheck?.status === "mismatch" && <span class="chip static">模型规格不一致</span>}
          {contractCheck?.status === "unavailable" && <span class="chip static">无结构化规格可核对</span>}
          {archiveCheck?.status === "matched" && <span class="chip static">归档模型与输入指纹一致</span>}
          {archiveCheck?.status === "mismatch" && <span class="chip static">归档模型或输入指纹不一致</span>}
          {stages.atc_compile?.status === "passed" && <span class="chip static">模型转换通过{retained.observed_soc && " · " + retained.observed_soc}</span>}
          {stages.funcsim?.status === "passed" && <span class="chip static">指令仿真通过{simulated?.values != null && " · 输出 " + simulated.values + " 个值"}</span>}
          {Number.isFinite(compared?.cosine) && <span class="chip static">余弦 {compared.cosine.toFixed(6)}
            {Number.isFinite(compared.threshold) && " / 门限 " + compared.threshold}</span>}
          {Number.isFinite(compared?.max_abs) && <span class="chip static">最大绝对误差 {compared.max_abs.toPrecision(6)}</span>}
        </div>
        <details><summary>查看原 ONNX 指纹</summary><p class="mono" style={{ overflowWrap: "anywhere" }}>{retained.model_sha256}</p></details>
      </section>}
      {evidenceReady && !failureStage && <details class="card case-analysis">
        <summary><h2>用例 AI 结论</h2><small class="dim">{analysis?.conclusion ? "已生成" : analysis?.error ? "分析失败" : "暂无结论"}</small></summary>
        {analysisContent}
      </details>}
      <div class="card task-panel case-info">
        {!harness && <p class="dim intent">{c.intent}</p>}
        {(harness || continuous) && <div class="section-actions">
          {c.harnessRound && <span>泛化第 {c.harnessRound} 轮</span>}
          {evidenceReady && !retained && <a class="btn" href={evidenceUrl}>下载本次执行证据</a>}
        </div>}
        <label class="round-select">执行尝试
          <select value={selected === c.attempt ? "latest" : selected} onChange={(e) => {
            setRound(e.target.value === "latest" ? null : Number(e.target.value));
            setOpen(null);
          }}>
            <option value="latest">第 {c.attempt + 1} 次（最新）</option>
            {rounds.map((n) => <option key={n} value={n}>第 {n + 1} 次 · {RUN_STATUS_LABEL[c.history[n].status] || c.history[n].status}</option>)}
          </select>
        </label>
        {prepared?.job_id && <a class="case-name" href={"/jobs/" + prepared.job_id + "/cases/" + prepared.case_id
          + "?attempt=" + prepared.attempt}>原模型来源</a>}
        {currentDetail?.error && <p class="dim">暂时无法读取本次执行的产物状态。</p>}
        {!retained && stages.onnx_build?.status === "passed" && currentDetail?.data?.original_available === false && <p class="dim">
          原始 ONNX 或输入产物已不可用，无法下载复现包或原样复现。
        </p>}
        {!failureStage && reproductionActions && <details>
          <summary>产物与种子</summary>{reproductionActions}
        </details>}
        {!!c.archiveFailureFiles?.length && <details>
          <summary>查看归档中的失败证据</summary><ul>{c.archiveFailureFiles.map((path) => <li key={path}>
            <a href={fileLink(id, `archive/${cid}/prior-evidence/${path}`)} target="_blank" rel="noreferrer">{path}</a>
          </li>)}</ul>
        </details>}
        {harness || prepared ? (!previous && <form class="task-form" onSubmit={rerun}>
          <button type="submit" class="btn" disabled={executing || j.status === "interrupted" || busy}>
            {busy ? "提交中…" : "按原规格重新执行"}
          </button>
        </form>) : previous ? (
          <details><summary>本轮使用的 Prompt</summary><pre class="case-prompt-history">{previous.prompt}</pre></details>
        ) : (
          <form class="task-form" onSubmit={rerun}>
            <label>用例 Prompt<textarea rows={4} maxLength={65536} required
              value={draft ?? c.prompt} onInput={(e) => setDraft(e.target.value)} /></label>
            {resumeContinuous && <p class="dim">持续泛化已中断，请先在执行总览继续任务。</p>}
            <button type="submit" class="btn primary" disabled={executing || resumeContinuous || busy || !(draft ?? c.prompt).trim()}>
              {busy ? "提交中…" : "保存并从头执行"}
            </button>
          </form>
        )}
        {error && <div class="err" role="alert">{error}</div>}
      </div>
      <div class="card case-flow">
        <MiniPipeline stages={stages} stageList={STAGE_LIST} options={j.options}
          selected={effOpen} onSelect={(stage) => { setOpen(stage); setJumpTo(stage); }} />
      </div>
      <div class="stage-stack" ref={stack}>
        {STAGE_LIST.map((s, index) => (
          <StageCard key={s + selected} stage={s} desc={harness && s === "generate" ? "按确认规格生成 IR JSON" : STAGE_DESC[s]}
            info={{ ...stages[s], status: caseStageStatus(stages, STAGE_LIST, index, j.options) }}
            logs={logs} caseId={cid} attempt={selected}
            open={effOpen === s} onToggle={() => setOpen(effOpen === s ? "" : s)}
            jobId={id}>
            {s === "generate" && stages.generate?.status === "passed" && (
              <IRGraphView jobId={id} caseId={cid} attempt={selected} />
            )}
            {s === "onnx_build" && showOnnxGraph && (originalModelAvailable
              ? <button type="button" class="btn" onClick={openModel}>打开模型查看器</button>
              : <IRGraphView jobId={id} caseId={cid} attempt={selected} model="onnx" />)}
            {s === "onnx_build" && !!contractCheck?.differences?.length && <section>
              <h3>规格差异</h3>
              <ul>{contractCheck.differences.map((item) => <li key={item.field}>
                <code>{item.field}</code> · 预期 {JSON.stringify(item.expected)} · 实际 {JSON.stringify(item.actual)}
              </li>)}</ul>
            </section>}
          </StageCard>
        ))}
      </div>
      {modelFile && <FileViewer jobId={id} file={modelFile} onClose={() => setModelFile(null)} />}
    </section>
  );
}
