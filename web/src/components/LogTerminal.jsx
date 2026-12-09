import { useLayoutEffect, useRef, useState } from "preact/hooks";

function isStream(line) {
  return line.kind === "thought" || line.kind === "answer";
}

export function LogTerminal({ logs, height = 260, title, llm = false, running = false }) {
  const [view, setView] = useState("answer");
  const [query, setQuery] = useState("");
  const box = useRef(null);
  const follows = useRef(true);
  const streamView = llm || logs.some(isStream);
  const blocks = [];
  let prev;
  for (const line of logs) {
    if (streamView && (view === "thought" ? line.kind !== "thought" : line.kind === "thought")) {
      if (!isStream(line)) prev = null;
      continue;
    }
    if (isStream(line) && prev?.kind === line.kind && prev.stage === line.stage) {
      prev.text += line.text;
    } else {
      prev = { kind: line.kind, text: line.text, stage: line.stage };
      blocks.push(prev);
    }
  }
  const q = query.trim().toLowerCase();
  const shown = q ? blocks.filter((line) => line.text.toLowerCase().includes(q)) : blocks;
  const onScroll = () => {
    const el = box.current;
    follows.current = el.scrollHeight - el.scrollTop - el.clientHeight <= 24;
  };
  useLayoutEffect(() => {
    const el = box.current;
    if (el && follows.current) el.scrollTop = el.scrollHeight;
  }, [logs, view, query]);
  const select = (kind) => {
    if (kind === view) return;
    follows.current = true;
    setView(kind);
  };

  if (!logs.length && !streamView) return null;
  const hasThought = logs.some((line) => line.kind === "thought");
  return (
    <div class="term-wrap">
      <div class="term-toolbar">
        {title && <b class="dim term-title">{title}</b>}
        {streamView && (
          <div class="chips small" role="group" aria-label="LLM 日志类型">
            <button type="button" class={"btn tiny" + (view === "answer" ? " primary" : "")}
              aria-pressed={view === "answer"} onClick={() => select("answer")}>输出内容</button>
            <button type="button" class={"btn tiny" + (view === "thought" ? " primary" : "")}
              aria-pressed={view === "thought"} onClick={() => select("thought")}>思考过程</button>
          </div>
        )}
        <input class="term-search" aria-label="过滤日志" placeholder="过滤日志"
          value={query} onInput={(e) => { follows.current = true; setQuery(e.target.value); }} />
      </div>
      <pre class="term log-output" ref={box} onScroll={onScroll} style={{ height }}>
        {shown.map((line, i) => <span key={i} class={"tl " + (line.kind || "info")}>{line.text}</span>)}
        {!shown.length && (
          <span class="dim">{q ? "没有匹配的日志"
            : view === "thought" && !hasThought ? (running ? "等待模型返回思考内容…" : "模型未返回思考内容")
            : running ? "等待输出…" : "暂无输出"}</span>
        )}
      </pre>
    </div>
  );
}

export function JobLLMLog({ logs, stage, running, title }) {
  const details = useRef(null);
  useLayoutEffect(() => {
    if (running && details.current) details.current.open = true;
  }, [running]);
  const stageLogs = logs.filter((line) => line.stage === stage);
  if (!stageLogs.length && !running) return null;
  return (
    <details class="card job-llm-log" ref={details}>
      <summary>{title}</summary>
      <LogTerminal logs={stageLogs} llm running={running} height={200} />
    </details>
  );
}
