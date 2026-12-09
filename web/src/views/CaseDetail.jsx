import { useEffect, useRef, useState } from "preact/hooks";
import { job, STAGE_LIST } from "../store/store.jsx";
import { JobPageNotice, JobPagePlaceholder, useJobPage } from "../components/JobPageState.jsx";
import { StageCard } from "../components/StageCard.jsx";
import { caseStageStatus, MiniPipeline, RUN_STATUS_LABEL } from "../components/Pipeline.jsx";
import { IRGraphView } from "../components/IRGraphView.jsx";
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
  const [jumpTo, setJumpTo] = useState(initialStage);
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
  const selected = c && round != null && (round === c.attempt || Object.hasOwn(c.history, round)) ? round : c?.attempt;
  const previous = c && selected !== c.attempt ? c.history[selected] : null;
  const stages = previous?.stages ?? c?.stages;
  const shownStatus = previous?.status ?? c?.status;
  const evidencePath = "/api/jobs/" + id + "/cases/" + cid + "/attempt-evidence?attempt=" + selected;
  const evidenceReady = ["passed", "failed"].includes(shownStatus) && stages?.onnx_build?.status === "passed";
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
  }, [evidencePath, evidenceReady]);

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
  const snapshotActions = currentDetail?.data?.original_available;
  const failedTensors = Object.entries(currentDetail?.data?.precision?.tensors || {}).filter(([, value]) => value.pass === false);
  const replay = async (action) => {
    setBusy(true);
    setError("");
    try {
      const result = await fetch("/api/jobs/" + id + "/cases/" + cid + "/" + action + "?attempt=" + selected, {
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

  return (
    <section>
      <header class="case-detail-header">
        <div class="head-actions">
          <button type="button" class="btn" onClick={() => route(taskPath)}>← 返回任务</button>
          <button type="button" class="btn" onClick={() => route(overviewPath)}>返回执行总览</button>
        </div>
        <div class="case-detail-title">
          <h1>{c.name}</h1>
          <span class={"tag " + (shownStatus === "passed" ? "ok" : shownStatus === "failed" ? "fail" : shownStatus === "running" ? "running" : "")}>
            {RUN_STATUS_LABEL[shownStatus] || shownStatus}
          </span>
        </div>
      </header>

      <JobPageNotice view={view} />
      <div class="card task-panel case-info">
        {!harness && <p class="dim intent">{c.intent}</p>}
        {(harness || continuous) && <div class="section-actions">
          {c.harnessRound && <span>泛化第 {c.harnessRound} 轮</span>}
          {["passed", "failed"].includes(shownStatus) && <a class="btn" href={evidenceUrl}>下载本次执行证据</a>}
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
        {currentDetail?.data?.original_available === false && <p class="dim">
          原始 ONNX 或输入产物已不可用，无法下载复现包或原样复现。
        </p>}
        {stages.compare?.status === "failed" && failedTensors.length > 0 && <section>
          <strong>精度比对失败</strong>
          {stages.atc_compile?.status === "passed" && stages.funcsim?.status === "passed" && <p>模型转换与仿真已通过。</p>}
          <ul>{failedTensors.map(([name, value]) => <li key={name}>
            {name}
            {value.cosine != null && " · 余弦 " + value.cosine.toFixed(6) + "（门限 " + value.threshold + "）"}
            {value.values_over_tolerance != null && " · " + value.values_over_tolerance + " / " +
              (value.golden_shape?.reduce((product, n) => product * n, 1) ?? "—") + " 个元素超限"}
            {value.atol != null && " · 绝对容差 " + value.atol}
            {value.rtol != null && " · 相对容差 " + value.rtol}
            {value.max_abs != null && " · 最大绝对误差 " + value.max_abs.toPrecision(6)}
          </li>)}</ul>
        </section>}
        {snapshotActions && <div class="head-actions">
          {currentDetail.data.reproducible && <button type="button" class="btn primary" disabled={busy}
            onClick={() => replay("reproduce")}>复现选中尝试</button>}
          <button type="button" class="btn" disabled={busy} onClick={() => replay("seed")}>作为种子验证</button>
          <a class="btn" href={"/api/jobs/" + id + "/cases/" + cid + "/reproduction.zip?attempt=" + selected}>下载复现包</a>
        </div>}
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
          </StageCard>
        ))}
      </div>
    </section>
  );
}
