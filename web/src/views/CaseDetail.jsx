import { useEffect, useState } from "preact/hooks";
import { job, STAGE_LIST, resetJob, loadSnapshot, subscribeEvents, disconnect } from "../store/store.jsx";
import { StageCard } from "../components/StageCard.jsx";
import { MiniPipeline, stageEnabled } from "../components/Pipeline.jsx";
import { IRGraphView } from "../components/IRGraphView.jsx";
import { route } from "../store/router.jsx";

const STAGE_DESC = {
  generate: "LLM 生成 IR JSON", ir_check: "DSL 结构深校验",
  onnx_build: "IR JSON → ONNX 转换", golden: "参考输入生成 + ORT golden 推理",
  atc_compile: "ATC 离线模型编译（docker）", funcsim: "NPU 指令仿真",
  compare: "golden vs 仿真 精度比对", plan: "任务拆解", analyze: "AI 综合归因",
};

export function CaseDetail({ id, cid }) {
  useEffect(() => {
    let active = true;
    if (job.value.jobId !== id) resetJob(id);
    loadSnapshot(id).then(() => { if (active) subscribeEvents(id); })
      .catch(() => { if (active) subscribeEvents(id); });
    return () => { active = false; disconnect(); };
  }, [id]);
  const j = job.value;
  const c = j.cases[cid];
  const [open, setOpen] = useState(null);
  const [round, setRound] = useState(null);
  const [draft, setDraft] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const rerun = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const r = await fetch("/api/jobs/" + id + "/cases/" + cid + "/rerun", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt: (draft ?? c.prompt).trim() }),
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

  if (!c) return <div class="empty">用例不存在或仍在拆解中 <button class="btn" onClick={() => route("/jobs/" + id)}>返回任务</button></div>;

  const selected = round ?? c.attempt;
  const previous = selected === c.attempt ? null : c.history[selected];
  const stages = previous?.stages ?? c.stages;
  const shownStatus = previous?.status ?? c.status;
  const logs = c.logs.filter((log) => log.attempt === selected);
  const effOpen = open ?? (STAGE_LIST.find((s) => stages[s]?.status === "failed") || STAGE_LIST[0]);
  const executing = ["running", "paused"].includes(j.status);
  const rounds = Object.keys(c.history).map(Number).sort((a, b) => b - a);

  return (
    <section>
      <header class="page-head">
        <button class="btn" onClick={() => route(`/jobs/${id}`)}>← 返回任务</button>
        <h1>{c.name}</h1>
        <span class={"tag " + (shownStatus === "passed" ? "ok" : shownStatus === "failed" ? "fail" : shownStatus === "running" ? "running" : "")}>
          {shownStatus}
        </span>
      </header>
      <div class="card task-panel">
        <p class="dim intent">{c.intent}</p>
        <label class="round-select">执行轮次
          <select value={round ?? "latest"} onChange={(e) => {
            setRound(e.target.value === "latest" ? null : Number(e.target.value));
            setOpen(null);
          }}>
            <option value="latest">第 {c.attempt + 1} 轮（最新）</option>
            {rounds.map((n) => <option key={n} value={n}>第 {n + 1} 轮 · {c.history[n].status}</option>)}
          </select>
        </label>
        {previous ? (
          <details><summary>本轮使用的 Prompt</summary><pre class="case-prompt-history">{previous.prompt}</pre></details>
        ) : (
          <form class="task-form" onSubmit={rerun}>
            <label>用例 Prompt<textarea rows={4} maxLength={65536} required
              value={draft ?? c.prompt} onInput={(e) => setDraft(e.target.value)} /></label>
            <button type="submit" class="btn primary" disabled={executing || busy || !(draft ?? c.prompt).trim()}>
              {busy ? "提交中…" : "保存并从头执行"}
            </button>
          </form>
        )}
        {error && <div class="err" role="alert">{error}</div>}
      </div>
      <div class="card case-flow">
        <MiniPipeline stages={stages} stageList={STAGE_LIST} options={j.options}
          selected={effOpen} onSelect={setOpen} />
      </div>
      <div class="stage-stack">
        {STAGE_LIST.map((s) => (
          <StageCard key={s + selected} stage={s} desc={STAGE_DESC[s]}
            info={stageEnabled(s, j.options) ? stages[s] || {} : { status: "skipped" }}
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
