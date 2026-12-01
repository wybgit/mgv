import { useEffect, useRef, useState } from "preact/hooks";
import { ChevronDown, CheckCircle2, XCircle, Loader2, MinusCircle } from "lucide-preact";
import { LogTerminal } from "./LogTerminal.jsx";
import { FileViewer } from "./FileViewer.jsx";
import { ArtifactTree } from "./ArtifactTree.jsx";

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
        <span class="chip static" title={`${k}=${v}`}>{k}={typeof v === "number" ? (Number.isInteger(v) ? v : v.toFixed(4)) : String(v).slice(0, 40)}</span>
      ))}
    </div>
  );
}

export function StageCard({ stage, desc, info, logs, caseId, open, onToggle, jobId, attempt, children }) {
  const status = info.status || "pending";
  const [viewer, setViewer] = useState(null);
  const ref = useRef(null);
  useEffect(() => {
    if (open && ref.current) ref.current.scrollIntoView({ block: "nearest" });
  }, [open]);

  const stageLogs = logs.filter((l) => l.stage === stage);

  return (
    <div ref={ref} class={"stage-card " + (open ? "open " : "") + status}>
      <div class="stage-head" onClick={onToggle}>
        <StatusIcon status={status} />
        <b class="stage-name">{stage}</b>
        <span class="dim">{desc}</span>
        {(info.elapsedS ?? info.elapsed_s) != null && <span class="mono dim">{info.elapsedS ?? info.elapsed_s}s</span>}
        <span class="grow" />
        {info.triage && status === "failed" && (
          <span class={"tag " + (info.triage === "suspected_defect" ? "fail" : "warn")}>{info.triage}</span>
        )}
        <ChevronDown size={16} class={"chev" + (open ? " up" : "")} />
      </div>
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
