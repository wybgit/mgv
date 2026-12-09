import { useState } from "preact/hooks";
import { ChevronDown, CheckCircle2, XCircle, Loader2, MinusCircle } from "lucide-preact";
import { LogTerminal } from "./LogTerminal.jsx";
import { FileViewer } from "./FileViewer.jsx";
import { ArtifactTree } from "./ArtifactTree.jsx";
import { RUN_STATUS_LABEL, STAGE_LABEL } from "./Pipeline.jsx";

function StatusIcon({ status }) {
  if (status === "passed") return <CheckCircle2 size={16} class="ok-i" />;
  if (status === "failed") return <XCircle size={16} class="fail-i" />;
  if (status === "running") return <Loader2 size={16} class="running-i spin" />;
  if (status === "skipped") return <MinusCircle size={16} class="dim" />;
  return <MinusCircle size={16} class="dim" />;
}

function SummaryChips({ summary }) {
  if (!summary || typeof summary !== "object") return null;
  const entries = Object.entries(summary).filter(
    ([k, v]) => !["files", "path"].includes(k) && (typeof v !== "object" || v === null));
  if (!entries.length) return null;
  return (
    <div class="chips small">
      {entries.slice(0, 8).map(([k, v]) => (
        <span class="chip static" title={`${k}=${v}`}>{k}={typeof v === "number" ? (k === "cosine" ? v.toFixed(6) : Number.isInteger(v) ? v : v.toPrecision(6)) : String(v).slice(0, 40)}</span>
      ))}
    </div>
  );
}

export function StageCard({ stage, desc, info, logs, caseId, open, onToggle, jobId, attempt, children }) {
  const status = info.status || "pending";
  const [viewer, setViewer] = useState(null);
  const stageLogs = logs.filter((l) => l.stage === stage);

  return (
    <div data-stage={stage} class={"stage-card " + (open ? "open " : "") + status}>
      <button type="button" class="stage-head" aria-expanded={open} onClick={onToggle}>
        <StatusIcon status={status} />
        <span class="stage-heading">
          <b class="stage-name">{STAGE_LABEL[stage] || stage}</b>
          <span class="stage-state">{RUN_STATUS_LABEL[status] || status}</span>
          <span class="dim">{desc}</span>
          {(info.elapsedS ?? info.elapsed_s) != null && <span class="mono dim">{info.elapsedS ?? info.elapsed_s}s</span>}
          {info.triage && status === "failed" && (
            <span class={"tag " + (info.triage === "suspected_defect" ? "fail" : "warn")}>{info.triage}</span>
          )}
        </span>
        <ChevronDown size={16} class={"chev" + (open ? " up" : "")} />
      </button>
      {open && (
        <div class="stage-body">
          {status === "failed" && info.error && <div class="err mono">{info.error}</div>}
          <SummaryChips summary={info.summary} />
          <LogTerminal logs={stageLogs} llm={stage === "generate"} running={status === "running"} />
          {children}
          <ArtifactTree jobId={jobId} caseId={caseId} stage={stage} attempt={attempt} status={status} onView={setViewer} />
        </div>
      )}
      {viewer && <FileViewer jobId={jobId} file={viewer} onClose={() => setViewer(null)} />}
    </div>
  );
}
