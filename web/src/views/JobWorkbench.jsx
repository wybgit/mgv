import { useEffect, useRef, useState } from "preact/hooks";
import { caseRows, job, STAGE_LIST } from "../store/store.jsx";
import { currentPath, route } from "../store/router.jsx";
import { useJobPage, JobPageNotice, JobPagePlaceholder } from "../components/JobPageState.jsx";
import { FilePreview, FileViewer } from "../components/FileViewer.jsx";
import { caseStageStatus, MiniPipeline, RUN_STATUS_LABEL, STAGE_LABEL } from "../components/Pipeline.jsx";
import { JobActionDialog, JobTabs } from "./JobDetail.jsx";
import "./JobWorkbench.css";

const EMPTY = { messages: [], files: [] };
const ACTIVE = ["pending", "running", "paused"];
const STATUS = { partial: "有失败", finished: "已汇总", absent: "无记录", completed: "执行结束", paused: "暂停", review: "待确认计划", ...RUN_STATUS_LABEL };
const ROLES = { main: "主 Agent", designer: "设计 Agent A", reviewer: "审核 Agent B" };
const PHASES = { intent: "复杂度判断", discussion_started: "开始讨论", proposal: "提案", review: "审核", decision: "裁决" };
const nameOf = (path) => path.split("/").pop();
const FILE_GROUPS = ["模型与规格", "验证报告", "日志", "其他文件"];

function artifactGroup(item) {
  const name = nameOf(item.path);
  if (item.stage === "plan" || (name === "ir.json" && item.stage === "generate") || name === "contract.json"
    || item.stage === "onnx_build" && name.endsWith(".onnx")) return FILE_GROUPS[0];
  if ((item.stage === "analyze" && name.endsWith(".json")) || item.stage === "case_analysis"
    || name === "report.json" || name === "target.json") {
    return FILE_GROUPS[1];
  }
  if (item.live || name === "oneclick.log" || (!item.path.includes("/workspace/") && name.endsWith(".log"))) return FILE_GROUPS[2];
  return FILE_GROUPS[3];
}

function artifactRank(item) {
  const name = nameOf(item.path);
  if (item.stage === "onnx_build" && name.endsWith(".onnx")) return 0;
  if (name === "ir.json") return 1;
  if (name === "contract.json" || name === "verdict.json" || name === "oneclick.log") return 2;
  return 3;
}

function ArtifactList({ files, selected, filter, active, onOpen }) {
  const groups = new Map(FILE_GROUPS.map((label) => [label, []]));
  for (const item of [...files].sort((a, b) => artifactRank(a) - artifactRank(b))) {
    groups.get(artifactGroup(item)).push(item);
  }
  if (!files.length) return <p class="wb-empty dim">{filter ? "没有匹配的文件"
    : active ? "等待产物发布" : "当前范围暂无产物"}</p>;
  return [...groups].map(([label, items]) => items.length > 0 && (
    <details class="wb-folder" open={label !== "其他文件" || !!filter} key={label}>
      <summary><span>{label}</span><small>{items.length}</small></summary>
      <ul>{items.map((item) => <li key={item.path}>
        <button type="button" class="wb-file" aria-pressed={item.path === selected} title={item.path}
          onClick={(event) => onOpen(item.path, event)}>
          <span>
            <strong>{nameOf(item.path)}</strong>
            <small>{STAGE_LABEL[item.stage] || "用例分析"}
              {item.path.includes("/workspace/") && " · " + item.path.split("/").at(-2)}</small>
          </span>
          <small>{item.live ? "正在追加" : item.failed ? "阶段未通过" : (item.size / 1024).toFixed(1) + " KB"}</small>
        </button>
      </li>)}</ul>
    </details>
  ));
}

export function JobWorkbench({ id, artifacts = false }) {
  const view = useJobPage(id);
  const state = job.value;
  const rows = caseRows.value;
  const params = new URLSearchParams(currentPath.value.split("?")[1]);
  const base = "/jobs/" + id;
  const path = base + (artifacts ? "/artifacts" : "/run");
  const active = ACTIVE.includes(state.status);
  const selectedCase = rows.find((row) => row.caseId === params.get("case")) || rows[0];
  const attempt = params.has("attempt") ? Number(params.get("attempt")) : selectedCase?.attempt;
  const caseId = selectedCase?.caseId;
  const requestedFile = params.get("file");
  const defaultView = useRef(null);
  if (view.state === "ready" && defaultView.current === null) {
    defaultView.current = state.options.mode === "full_auto" && state.planStatus !== "passed"
      ? "discussion" : "flow";
  }
  const conversation = !artifacts && (params.get("view") || defaultView.current) === "discussion";
  const [inventory, setInventory] = useState({ value: EMPTY });
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  const [filter, setFilter] = useState("");
  const [role, setRole] = useState("");
  const [batch, setBatch] = useState("");
  const [round, setRound] = useState("");
  const [cancelOpen, setCancelOpen] = useState(false);
  const [cancelBusy, setCancelBusy] = useState(false);
  const [cancelError, setCancelError] = useState("");
  const previousFocus = useRef(null);
  const closeButton = useRef(null);
  const feed = useRef(null);
  const atBottom = useRef(true);
  const scope = [id, caseId, attempt].join("|");
  const { files, messages } = inventory.scope === scope ? inventory.value : EMPTY;
  const file = files.find((item) => item.path === requestedFile);
  const inReview = (phase) => messages.some((message) => message.phase === phase);
  const stages = attempt === selectedCase?.attempt ? selectedCase?.stages : selectedCase?.history?.[attempt]?.stages;
  const selectedStage = params.get("stage") || STAGE_LIST.find((key) => stages?.[key]?.status === "running")
    || [...STAGE_LIST].reverse().find((key) => stages?.[key]?.status) || "generate";

  const setPath = (values, target = path, replace = false) => {
    const updated = new URLSearchParams(params);
    for (const [key, value] of Object.entries(values)) {
      if (value == null || value === "") updated.delete(key);
      else updated.set(key, value);
    }
    route(target + (updated.size ? "?" + updated : ""), replace);
  };
  const openFile = (name, event) => {
    previousFocus.current = event.currentTarget;
    setPath({ file: name, case: caseId, attempt, view: conversation ? "discussion" : "flow" });
  };
  const closeFile = () => {
    setPath({ file: null }, path, true);
    requestAnimationFrame(() => previousFocus.current?.focus());
  };

  useEffect(() => {
    if (view.state !== "ready") return;
    const controller = new AbortController();
    const query = new URLSearchParams();
    if (caseId) query.set("case_id", caseId);
    if (attempt != null) query.set("attempt", attempt);
    let timer;
    async function refresh() {
      try {
        const response = await fetch("/api/jobs/" + id + "/workbench?" + query,
          { signal: controller.signal, cache: "no-store" });
        if (!response.ok) throw new Error();
        const value = await response.json();
        if (!controller.signal.aborted) {
          setInventory({ scope, value });
          setError("");
        }
      } catch {
        if (!controller.signal.aborted) setError("工作台数据加载失败");
      } finally {
        if (active && !controller.signal.aborted) timer = setTimeout(refresh, 1500);
      }
    }
    void refresh();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [scope, active, view.state, reload]);

  useEffect(() => {
    if (requestedFile) closeButton.current?.focus();
    else if (previousFocus.current) previousFocus.current.focus();
  }, [requestedFile]);

  useEffect(() => {
    if (conversation && atBottom.current && feed.current) feed.current.scrollTop = feed.current.scrollHeight;
  }, [conversation, messages.length, role, round, batch]);

  if (view.state !== "ready") return <JobPagePlaceholder view={view} />;
  const intentOnly = conversation && params.get("phase") === "intent";
  const shownMessages = messages.filter((message) =>
    (!batch || String(message.batch || 1) === batch) &&
    (intentOnly ? message.phase === "intent" :
      (!role || message.role === role) && (!round || String(message.round) === round)));
  const shownFiles = files.filter((item) => (artifacts || item.stage === selectedStage
    || (selectedStage === "funcsim" && item.stage === "atc_compile"))
    && item.path.toLowerCase().includes(filter.trim().toLowerCase()));
  const stoppedBeforeCases = !rows.length && ["failed", "cancelled", "interrupted"].includes(state.status);
  const unstarted = stoppedBeforeCases ? (state.status === "failed" ? "blocked" : state.status) : "pending";
  const schedule = [
    ["intent", "意图识别", inReview("intent") ? "passed" : state.planStatus],
    ["discussion", "讨论与计划", state.options.mode !== "full_auto" ? "skipped"
      : inReview("decision") ? state.planStatus : active && inReview("proposal") ? "running"
      : active ? "pending" : "absent"],
    ["execute", "用例执行", rows.some((row) => row.status === "running") ? "running"
      : rows.length && rows.every((row) => row.status === "passed") ? "passed"
        : rows.some((row) => row.status === "failed") ? "failed" : unstarted],
    ["analyze", "分析", state.options.do_analyze === false ? "skipped"
      : state.analyzeStatus === "pending" ? active ? unstarted : "absent" : state.analyzeStatus],
    ["done", "汇总", state.status === "completed" ? rows.some((row) => row.status === "failed") ? "partial" : "finished" : state.status],
  ];
  const selectedPhase = intentOnly ? "intent" : conversation ? "discussion" : selectedStage === "analyze" ? "analyze" : "execute";

  async function stop() {
    setCancelBusy(true);
    setCancelError("");
    try {
      const response = await fetch("/api/jobs/" + id + "/cancel", { method: "POST" });
      if (!response.ok) throw new Error();
      setCancelOpen(false);
    } catch { setCancelError("停止任务失败，请重试"); }
    finally { setCancelBusy(false); }
  }

  return <section class="workbench" onKeyDown={(event) => {
    if (requestedFile && event.key === "Escape" && !cancelOpen) { event.preventDefault(); closeFile(); }
  }}>
    <header class="page-head workbench-head">
      <div>
        <h1>{artifacts ? "任务产物" : "运行过程"}</h1>
        <span class="dim">{id} · {state.options.soc} · {STATUS[state.status] || state.status}
          {state.options.mode === "full_auto" && (" · 全自动 · " +
            ({opencode: "OpenCode", claude: "Claude Code"}[state.options.agent_backend] || "当前模型配置"))}
          {state.options.force_discussion && " · 强制讨论"}</span>
      </div>
      <div class="section-actions">
        {!active && <a class="btn" href={base + "/overview"}>查看执行总览</a>}
        {active && <button class="btn" onClick={() => setCancelOpen(true)}>停止任务</button>}
      </div>
    </header>
    <JobTabs id={id} active={artifacts ? "artifacts" : "run"} />
    <JobPageNotice view={view} />
    {state.executionError && <p class="err" role="alert">{state.executionError}</p>}
    {error && <p class="err" role="alert">{error} <button class="btn tiny" onClick={() => setReload(reload + 1)}>重试</button></p>}
    <div class={artifacts ? "artifact-space" : "run-space"}>
    {!artifacts && <nav class="wb-steps" aria-label="任务阶段">
      <h2>任务阶段</h2>
      {schedule.map(([key, label, status]) => <button key={key} type="button" class={"wb-step phase-" + status}
        aria-pressed={key === selectedPhase}
        onClick={() => key === "done" ? route(base + "/overview")
          : setPath({ view: ["discussion", "intent"].includes(key) ? "discussion" : "flow",
            phase: key === "intent" ? "intent" : null, stage: key === "analyze" ? "analyze" : null, file: null })}>
        <strong>{label}</strong><span>{STATUS[status] || "等待"}</span>
      </button>)}
    </nav>}
    <div class={"workbench-layout" + (artifacts ? " workbench-files" : "")}>
      <section class="card wb-main">
        {!artifacts && <div class="wb-switch" role="group" aria-label="运行视图">
          <button type="button" aria-pressed={!conversation} onClick={() => setPath({ view: "flow", phase: null, file: null })}>流程</button>
          <button type="button" aria-pressed={conversation} onClick={() => setPath({ view: "discussion", phase: null, file: null })}>Agent 对话</button>
        </div>}
        {artifacts && <h2 class="wb-list-title">文件目录</h2>}
        {conversation ? <>
          <div class="section-actions wb-filters">
            {state.options.continuous && <label>泛化批次 <select aria-label="泛化批次" value={batch} onChange={(e) => {
              setBatch(e.currentTarget.value); setRound("");
            }}>
              <option value="">全部</option>
              {[...new Set(messages.map(item => item.batch || 1))].map(n => <option key={n} value={n}>{n}</option>)}
            </select></label>}
            {intentOnly ? <button class="btn tiny" onClick={() => setPath({ phase: null })}>查看全部讨论</button> : <>
            <label>讨论轮次 <select value={round} onChange={(e) => setRound(e.currentTarget.value)}>
              <option value="">全部</option>
              {[...new Set(messages.map((item) => item.round))].filter(Boolean).map((n) => <option key={n} value={n}>{n}</option>)}
            </select></label>
            <label>角色 <select value={role} onChange={(e) => setRole(e.currentTarget.value)}>
              <option value="">全部</option>
              {Object.entries(ROLES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
            </select></label>
            </>}
          </div>
          <ol class="wb-message-feed" ref={feed} onScroll={(event) => {
            const element = event.currentTarget;
            atBottom.current = element.scrollHeight - element.scrollTop - element.clientHeight < 48;
          }}>
            {!shownMessages.length && <li class="dim">{active ? "等待 Agent 消息" : "无匹配的 Agent 消息"}</li>}
            {shownMessages.map((message) => <li class={"wb-message role-" + message.role} key={message.id}>
              <span class="agent-mark" aria-hidden="true">{{main:"主", designer:"A", reviewer:"B"}[message.role] || "·"}</span>
              <div><strong>{ROLES[message.role] || message.role}</strong>
                <small class="dim">{state.options.continuous && " · 泛化 " + (message.batch || 1)} · {PHASES[message.phase]}{message.round > 0 && " · 第 " + message.round + " 轮"}
                  {" · " + new Date(message.time * 1000).toLocaleTimeString("zh-CN", { hour12: false })}</small></div>
              {message.text.length > 300 ? <details class="wb-long-message">
                <summary>{message.text.slice(0, 180).trim()}… <span>展开消息</span></summary>
                <p>{message.text}</p>
              </details> : <p>{message.text}</p>}
              {message.artifact && <button class="btn tiny" onClick={(event) => openFile(message.artifact, event)}>
                查看计划 v{message.version}</button>}
            </li>)}
          </ol>
        </> : <>
          <div class="section-actions wb-filters">
            {!artifacts && <strong>{rows.filter((row) => row.stages.onnx_build?.status === "passed").length} / {rows.length} 已生成 ONNX</strong>}
            {selectedCase && <>
              <label>用例 <select value={caseId} onChange={(e) => setPath({ case: e.currentTarget.value, attempt: null, stage: null, file: null })}>
                {rows.map((row) => <option key={row.caseId} value={row.caseId}>{row.name}</option>)}
              </select></label>
              <label>尝试 <select value={attempt} onChange={(e) => setPath({ attempt: e.currentTarget.value, case: caseId, file: null })}>
                {[...Object.keys(selectedCase.history || {}).map(Number), selectedCase.attempt].map((n) =>
                  <option key={n} value={n}>{n + 1}</option>)}
              </select></label>
            </>}
            {artifacts && <input aria-label="搜索文件" placeholder="搜索文件名" value={filter}
              onInput={(event) => setFilter(event.currentTarget.value)} />}
          </div>
          {!artifacts && selectedCase && <>
            <MiniPipeline stages={stages} stageList={STAGE_LIST} options={state.options}
              selected={selectedStage} onSelect={(stage) => setPath({ stage, case: caseId, attempt, file: null })} />
            <p class="dim">{STAGE_LABEL[selectedStage]} · {STATUS[STAGE_LIST.includes(selectedStage)
              ? caseStageStatus(stages, STAGE_LIST, STAGE_LIST.indexOf(selectedStage), state.options)
              : state.analyzeStatus]}
              {stages?.[selectedStage]?.elapsed_s != null && " · " + stages[selectedStage].elapsed_s + " 秒"}</p>
            {stages?.[selectedStage]?.error && <p class="err">{stages[selectedStage].error}</p>}
          </>}
          <ArtifactList files={shownFiles} selected={requestedFile} filter={filter} active={active} onOpen={openFile} />
        </>}
      </section>
      {artifacts && <aside class="card wb-preview" aria-label="文件预览">
        {requestedFile ? <>
          <header class="wb-preview-head">
            <div class="wb-preview-title" title={requestedFile}>
              <strong>{nameOf(requestedFile)}</strong>
              <small>{file && (STAGE_LABEL[file.stage] || "用例分析")}</small>
            </div>
            {file && <a class="btn tiny" href={"/api/jobs/" + id + "/files?mode=download&path=" + encodeURIComponent(file.path)}>下载</a>}
            <button type="button" class="btn tiny" ref={closeButton} onClick={closeFile}>关闭预览</button>
          </header>
          {file ? <div class="wb-preview-content"><FilePreview key={file.path} jobId={id} file={file} onDismiss={closeFile} /></div>
            : <p class="wb-empty dim">等待文件或文件已不可用。</p>}
        </> : <div class="preview-start">
          <h2>从左侧选择文件预览</h2>
          <p class="dim">{shownFiles.length} 个可用文件</p>
          {[[".onnx", "ONNX 模型"], ["ir.json", "图结构"], ["report.json", "验证报告"], [".log", "执行日志"]].map(([ext, title]) => {
            const item = shownFiles.find(entry => entry.path.endsWith(ext));
            return item && <button class="btn" key={ext} title={item.path}
              onClick={event => openFile(item.path, event)}><strong>{title}</strong>{nameOf(item.path)}</button>;
          })}
        </div>}
      </aside>}
    </div>
    </div>
    {!artifacts && file && <FileViewer key={file.path} jobId={id} file={file} onClose={closeFile} />}
    {!artifacts && requestedFile && !file && <p class="dim">等待文件或文件已不可用。{" "}
      <button type="button" class="btn tiny" onClick={closeFile}>清除文件定位</button></p>}
    {cancelOpen && <JobActionDialog title="停止任务" onClose={() => setCancelOpen(false)}>
      <p>停止当前执行，已生成的产物可继续查看。</p>
      {cancelError && <p class="err" role="alert">{cancelError}</p>}
      <button class="btn" disabled={cancelBusy} onClick={stop}>确认停止</button>
    </JobActionDialog>}
  </section>;
}
