import { signal, computed } from "@preact/signals";

/** 事件幂等 reducer 状态树。cursor = 已应用的最大事件 id。 */

const STAGES = ["generate", "ir_check", "onnx_build", "golden", "atc_compile", "funcsim", "compare"];
const JOB_STAGES = ["plan", "analyze"];

function newJobState() {
  return {
    jobId: "", prompt: "", status: "loading", options: {}, createdTs: 0,
    stats: {}, verdict: {}, coverage: null,
    cases: {},           // caseId -> {name,intent,seq,status,attempt,retryUsed,stages:{},logs:[]}
    jobLogs: [],         // job 级事件日志（plan/analyze 的 llm.delta / stage.log）
    caseOrder: [],
    planStatus: "pending", analyzeStatus: "pending", analysisError: "",
  };
}

export const job = signal(newJobState());
export const cursor = signal(0);
export const connected = signal(false);
export const jobsList = signal([]);

const ANSI_RE = /\x1b\[[0-9;]*m/g;
function cleanLogText(t) {
  let s = t.replace(ANSI_RE, "");
  if (s.includes("\r")) {
    // \r 进度条：只保留最终段（与后端 _clean_log_line 策略一致）
    const segs = s.split("\r").filter((x) => x.trim());
    s = segs.length ? segs[segs.length - 1] : "";
  }
  return s;
}

export function resetJob(jobId) {
  job.value = { ...newJobState(), jobId };
  cursor.value = 0;
}

/** 应用一个事件（幂等：id<=cursor 丢弃）。 */
export function applyEvent(ev) {
  if (ev.id <= cursor.value) return;
  cursor.value = ev.id;
  const j = job.value;
  const p = ev.payload || {};
  switch (ev.type) {
    case "job.submitted":
      j.prompt = p.prompt || j.prompt;
      j.options = p.options || {};
      break;
    case "job.status":
      j.status = p.status;
      if (p.clear_verdict) { j.verdict = {}; j.analyzeStatus = "pending"; j.analysisError = ""; }
      break;
    case "stage.started":
      if (!ev.case_id) {
        const nm = ev.stage || p.stage;
        if (nm === "plan") j.planStatus = "running";
        if (nm === "analyze") { j.analyzeStatus = "running"; j.analysisError = ""; }
        j.jobLogs.push({ kind: "system", text: `▸ ${nm} 开始`, stage: nm });
      } else {
        const c = j.cases[ev.case_id];
        if (c) {
          c.status = "running";
          c.attempt = p.attempt ?? c.attempt;
          c.stages[ev.stage] = { status: "running", attempt: p.attempt };
        }
      }
      break;
    case "stage.completed":
      if (!ev.case_id) {
        const nm2 = ev.stage || p.stage;
        if (nm2 === "plan") j.planStatus = "passed";
        if (nm2 === "analyze") j.analyzeStatus = "passed";
        const sum = p.summary ? JSON.stringify(p.summary) : "";
        j.jobLogs.push({ kind: "info", text: `✓ ${nm2} 完成${sum ? " " + sum : ""}（${p.elapsed_s ?? "?"}s）`, stage: nm2 });
      } else {
        const c = j.cases[ev.case_id];
        if (c) c.stages[ev.stage] = { ...(c.stages[ev.stage] || {}), status: "passed", summary: p.summary, elapsedS: p.elapsed_s };
      }
      break;
    case "stage.failed":
      if (!ev.case_id) {
        const nm3 = ev.stage || p.stage;
        const stopped = ["cancelled", "interrupted"].includes(p.triage) ? p.triage : "failed";
        if (nm3 === "plan") j.planStatus = stopped;
        if (nm3 === "analyze") { j.analyzeStatus = stopped; j.analysisError = p.error || ""; }
        j.jobLogs.push({ kind: "error", text: `✗ ${nm3} 失败: ${p.error || ""}`, stage: nm3 });
      } else {
        const c = j.cases[ev.case_id];
        const status = ["cancelled", "interrupted"].includes(p.triage) ? p.triage : "failed";
        if (c) c.stages[ev.stage] = { ...(c.stages[ev.stage] || {}), status, error: p.error,
          triage: p.triage, summary: p.summary, elapsedS: p.elapsed_s };
      }
      break;
    case "case.created": {
      if (!j.cases[ev.case_id]) j.caseOrder.push(ev.case_id);
      j.cases[ev.case_id] = {
        caseId: ev.case_id, name: p.name, intent: p.intent, seq: p.seq, task: p.task, scenario: p.scenario,
        prompt: p.rebuild_prompt || p.intent, history: {},
        status: "pending", attempt: 0, retryUsed: 0, stages: {}, logs: [],
      };
      break;
    }
    case "case.restarted": {
      const c = j.cases[ev.case_id];
      if (c) {
        if (p.attempt > c.attempt) {
          c.history[c.attempt] = { prompt: p.previous_prompt ?? c.prompt, status: c.status, stages: { ...c.stages } };
        }
        c.status = "running";
        c.attempt = p.attempt;
        c.prompt = p.rebuild_prompt ?? c.prompt;
        c.retryUsed = p.retry_used ?? c.retryUsed;
        for (const stage of p.stages) delete c.stages[stage];
      }
      if (p.clear_coverage) j.coverage = null;
      break;
    }
    case "case.retry": {
      const c = j.cases[ev.case_id];
      if (c) {
        c.history[c.attempt] = { prompt: c.prompt, status: "failed", stages: { ...c.stages } };
        c.attempt = p.attempt;
        c.status = "running";
        c.retryUsed++;
        c.logs.push({ kind: "system", attempt: c.attempt, stage: c.logs.filter((l) => l.stage).slice(-1)[0]?.stage, text: `— 自动修复 第${p.attempt}次（预算剩${p.budget_left}）：${p.error}` });
        for (const s of Object.keys(c.stages)) delete c.stages[s];
      }
      break;
    }
    case "case.completed": {
      const c = j.cases[ev.case_id];
      if (c) { c.status = p.status; c.attempt = p.attempt; c.retryUsed = p.retry_used ?? c.retryUsed; }
      break;
    }
    case "llm.delta": {
      const line = { kind: p.kind, text: p.text, stage: ev.stage || null };
      const c = ev.case_id ? j.cases[ev.case_id] : null;
      if (c) c.logs.push({ ...line, attempt: c.attempt });
      else j.jobLogs.push({ ...line, stage: ev.stage || "plan" });
      break;
    }
    case "stage.log": {
      const line = { kind: p.level || "info", text: cleanLogText(p.line), stage: ev.stage };
      const c = ev.case_id ? j.cases[ev.case_id] : null;
      if (c) c.logs.push({ ...line, attempt: c.attempt });
      else j.jobLogs.push(line);
      break;
    }
    case "job.coverage":
      j.coverage = p;
      break;
    case "job.analyze.completed":
      j.verdict = p;
      break;
    case "job.completed":
      j.stats = p;
      j.status = p.status || (j.status === "cancelled" ? "cancelled" : "completed");
      break;
    case "job.interrupted":
      j.status = "interrupted";
      break;
    case "job.failed":
      j.status = "failed";
      break;
  }
  job.value = { ...j };
}

/** 快照对齐：拉快照定状态骨架，再从 0 全量回放事件补日志，最后订阅增量。 */
export async function loadSnapshot(jobId) {
  const r = await fetch(`/api/jobs/${jobId}`);
  if (job.value.jobId !== jobId) return;
  if (!r.ok) {
    job.value = { ...newJobState(), jobId, status: "notfound" };
    return;
  }
  const s = await r.json();
  if (job.value.jobId !== jobId) return;
  const j = { ...newJobState(), jobId };
  j.prompt = s.prompt; j.status = s.status;
  j.options = s.options || {}; j.stats = s.stats || {}; j.verdict = s.verdict || {};
  j.coverage = s.coverage?.case_ids ? s.coverage : null;
  j.caseOrder = [];
  j.cases = {};
  for (const c of s.cases || []) {
    const stages = {};
    for (const [name, info] of Object.entries(c.stages || {})) stages[name] = info;
    j.cases[c.case_id] = {
      caseId: c.case_id, name: c.name, intent: c.intent, seq: c.seq, task: c.task, scenario: c.scenario,
        prompt: c.rebuild_prompt || c.intent, history: c.history || {},
      status: c.status, attempt: c.attempt, retryUsed: c.retry_used,
      stages, logs: [],
    };
    j.caseOrder.push(c.case_id);
  }
  j.planStatus = j.caseOrder.length ? "passed" : (s.status === "loading" ? "running" : "pending");
  j.analyzeStatus = s.analysis_status || (s.verdict?.category ? "passed" : "pending");
  j.analysisError = s.analysis_error || "";
  job.value = j;
  // 全量事件回放：重建 case logs / job logs（cursor 从 0 起，applyEvent 幂等）
  cursor.value = 0;
  const er = await fetch(`/api/events/replay?job_id=${encodeURIComponent(jobId)}`);
  if (er.ok) {
    const events = await er.json();
    if (job.value.jobId !== jobId) return;
    job.value = { ...job.value, cases: {}, caseOrder: [] };
    for (const ev of events) {
      if (ev.id <= s.last_event_id) applyEvent(ev);
    }
    const restored = job.value;
    const cases = {};
    for (const c of s.cases || []) {
      cases[c.case_id] = {
        caseId: c.case_id, name: c.name, intent: c.intent, seq: c.seq, task: c.task, scenario: c.scenario,
        prompt: c.rebuild_prompt || c.intent, history: c.history || {},
        status: c.status, attempt: c.attempt, retryUsed: c.retry_used, stages: c.stages || {},
        logs: restored.cases[c.case_id]?.logs || [],
      };
    }
    job.value = { ...restored, cases, caseOrder: Object.keys(cases), status: s.status,
      verdict: s.verdict || {}, stats: s.stats || {}, coverage: s.coverage?.case_ids ? s.coverage : null,
      analyzeStatus: s.analysis_status || restored.analyzeStatus,
      analysisError: s.analysis_error || restored.analysisError };
    for (const ev of events) {
      if (ev.id > s.last_event_id) applyEvent(ev);
    }
  }
}

/** SSE 订阅：断线退避重连带 since。 */
let es = null;
let reconnectTimer;
export function subscribeEvents(jobId) {
  disconnect();
  const open = () => {
    const url = `/api/events?job_id=${encodeURIComponent(jobId)}&since=${cursor.value}`;
    es = new EventSource(url);
    es.onopen = () => { connected.value = true; };
    es.onmessage = (m) => {
      try { applyEvent(JSON.parse(m.data)); } catch { /* 忽略坏帧 */ }
    };
    es.onerror = () => {
      connected.value = false;
      es && es.close();
      reconnectTimer = setTimeout(open, 3000); // 退避重连，cursor 保证无损
    };
  };
  open();
}

export function disconnect() {
  clearTimeout(reconnectTimer);
  if (es) { es.close(); es = null; }
  connected.value = false;
}

export async function refreshJobsList() {
  const r = await fetch("/api/jobs");
  if (r.ok) jobsList.value = await r.json();
}

export const caseRows = computed(() => {
  const j = job.value;
  return j.caseOrder.map((id) => j.cases[id]).filter(Boolean);
});

export const bigStats = computed(() => {
  const rows = caseRows.value;
  const passed = rows.filter((c) => c.status === "passed").length;
  return {
    total: rows.length, passed, failed: rows.filter((c) => c.status === "failed").length,
    rate: rows.length ? Math.round((passed / rows.length) * 100) : 0,
  };
});

export const STAGE_LIST = STAGES;
export const JOB_STAGE_LIST = JOB_STAGES;
