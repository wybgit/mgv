import { batch, signal, computed } from "@preact/signals";

/** 事件幂等 reducer 状态树。cursor = 已应用的最大事件 id。 */

const STAGES = ["generate", "ir_check", "onnx_build", "golden", "atc_compile", "funcsim", "compare"];
const JOB_STAGES = ["plan", "analyze"];

function newJobState() {
  return {
    jobId: "", prompt: "", status: "loading", options: {}, createdTs: 0,
    stats: {}, verdict: {}, coverage: null, harnessProgress: {}, executionError: "",
    cases: {},           // caseId -> {name,intent,seq,status,attempt,retryUsed,stages:{},logs:[]}
    jobLogs: [],         // job 级事件日志（plan/analyze 的 llm.delta / stage.log）
    caseOrder: [],
    planStatus: "pending", analyzeStatus: "pending", analysisError: "",
  };
}

export const job = signal(newJobState());
export const cursor = signal(0);
export const eventConnection = signal("idle");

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
      if (p.clear_verdict) { j.verdict = {}; j.analyzeStatus = "pending"; j.analysisError = ""; j.executionError = ""; }
      break;
    case "job.git.uploaded":
      j.options = { ...j.options, git_upload: p };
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
        prompt: p.rebuild_prompt || p.intent, history: {}, harnessRound: p.harness_round,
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
    case "case.analysis.completed": {
      const c = j.cases[ev.case_id];
      if (c) c.analysisRevision = ev.id;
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
    case "harness.extended":
      j.options = { ...j.options, harness: p.campaign };
      break;
    case "harness.progress":
      j.harnessProgress = p;
      break;
    case "job.knowledge.selected":
      j.options = { ...j.options, scenarios: p.scenarios, knowledge_selection: p.status };
      break;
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
      j.executionError = p.error || "";
      break;
  }
  job.value = { ...j };
}

function snapshotCases(cases, previous) {
  return Object.fromEntries(cases.map((c) => [c.case_id, {
    caseId: c.case_id, name: c.name, intent: c.intent, seq: c.seq, task: c.task, scenario: c.scenario,
    prompt: c.rebuild_prompt || c.intent, history: c.history || {}, harnessRound: c.harness_round,
    archiveFailureFiles: c.archive_failure_files,
    status: c.status, attempt: c.attempt, retryUsed: c.retry_used,
    stages: c.stages || {}, logs: previous?.[c.case_id]?.logs || [],
  }]));
}

/** Load current state first, then rebuild available log history from its events. */
export async function loadSnapshot(jobId, signal) {
  const valid = () => !signal.aborted && job.value.jobId === jobId;
  const r = await fetch("/api/jobs/" + encodeURIComponent(jobId), { signal });
  if (!valid()) return null;
  if (r.status === 404) {
    job.value = { ...newJobState(), jobId, status: "notfound" };
    return null;
  }
  if (!r.ok) throw new Error("任务数据加载失败");
  const s = await r.json();
  if (!valid()) return null;
  const cases = s.cases || [];
  const previous = job.value;
  const snapshot = {
    ...newJobState(), jobId,
    prompt: s.prompt, status: s.status, options: s.options || {}, stats: s.stats || {}, verdict: s.verdict || {},
    coverage: s.coverage?.case_ids ? s.coverage : null, harnessProgress: s.harness_progress || {},
    cases: snapshotCases(cases, previous.cases), caseOrder: cases.map((c) => c.case_id),
    jobLogs: previous.jobLogs, planStatus: cases.length ? "passed" : previous.planStatus,
    analyzeStatus: s.analysis_status || (s.verdict?.category ? "passed" : "pending"),
    analysisError: s.analysis_error || "", executionError: s.execution_error || "",
  };
  job.value = snapshot;
  const snapshotId = s.last_event_id ?? 0;
  cursor.value = snapshotId;

  try {
    const replay = await fetch("/api/events/replay?job_id=" + encodeURIComponent(jobId), { signal });
    if (!replay.ok) throw new Error("历史日志加载失败");
    const events = await replay.json();
    if (!valid()) return null;
    if (!Array.isArray(events)) throw new Error("历史日志格式错误");
    batch(() => {
      cursor.value = 0;
      job.value = { ...newJobState(), jobId };
      for (const event of events) {
        if (event.id <= snapshotId) applyEvent(event);
      }
      const history = job.value;
      job.value = { ...snapshot, jobLogs: history.jobLogs,
        executionError: snapshot.status === "failed" ? snapshot.executionError || history.executionError : "",
        planStatus: history.planStatus === "pending" ? snapshot.planStatus : history.planStatus,
        cases: snapshotCases(cases, history.cases) };
      cursor.value = snapshotId;
      for (const event of events) {
        if (event.id > snapshotId) applyEvent(event);
      }
    });
    return { historyError: false };
  } catch {
    if (!valid()) return null;
    batch(() => { job.value = snapshot; cursor.value = snapshotId; });
    return { historyError: true };
  }
}

let source = null;
let reconnectTimer;
let subscription = 0;

export function subscribeEvents(jobId) {
  disconnect();
  const generation = subscription;
  const open = () => {
    if (subscription !== generation || job.value.jobId !== jobId) return;
    const url = "/api/events?job_id=" + encodeURIComponent(jobId) + "&since=" + cursor.value;
    const stream = new EventSource(url);
    source = stream;
    stream.onopen = () => {
      if (source === stream) eventConnection.value = "connected";
    };
    stream.onmessage = (message) => {
      if (source !== stream) return;
      try {
        const event = JSON.parse(message.data);
        if (event.job_id === jobId) applyEvent(event);
      } catch { /* malformed event */ }
    };
    stream.onerror = () => {
      if (source !== stream) return;
      stream.close();
      source = null;
      eventConnection.value = "reconnecting";
      reconnectTimer = setTimeout(open, 3000);
    };
  };
  open();
}

export function disconnect() {
  subscription++;
  clearTimeout(reconnectTimer);
  source?.close();
  source = null;
  eventConnection.value = "idle";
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
