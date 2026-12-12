import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { createPortal } from "preact/compat";
import { route } from "../store/router.jsx";

const CHANGE = { added: "新增", updated: "更新", unchanged: "内容相同" };
const OUTCOME = { passed: "通过", failed: "失败", skipped: "未启用", blocked: "未执行", not_run: "未执行",
  pending: "未执行", cancelled: "已取消", interrupted: "已中断", running: "执行中" };
const STAGES = { golden: "Golden", atc_compile: "转换", funcsim: "仿真", compare: "精度" };

function ExecutionNote({ execution }) {
  const stages = execution?.stages || {};
  return <small class="dim">{Object.entries(STAGES).map(([key, label]) =>
    label + " " + (OUTCOME[stages[key]?.status] || "未执行")).join(" · ")}</small>;
}

function Environment({ source, local }) {
  const rows = [
    ["目标 SoC", source?.soc, local?.soc],
    ["镜像", source?.image, local?.image],
    ["镜像标识", source?.image_id, local?.image_id],
    ["验证阶段", pipelineText(source?.pipeline), pipelineText(local?.pipeline)],
    ["精度阈值", precisionText(source?.precision), precisionText(local?.precision)],
    ["DSL 版本", source?.dsl_schema, local?.dsl_schema],
    ["ONNX / NumPy", source && `${source.onnx_version} / ${source.numpy_version}`,
      local && `${local.onnx_version} / ${local.numpy_version}`],
  ];
  const differs = ([, archived, current]) => archived != null && current != null && archived !== current;
  return <dl class="git-environment">{rows.sort((a, b) => Number(differs(b)) - Number(differs(a))).map(([name, archived, current]) => <div key={name}>
    <dt>{name}{archived != null && current != null && archived !== current && <small class="dim"> · 有差异</small>}</dt>
    <dd>归档 {archived ?? "未记录"}</dd>
    <dd>本地 {current ?? "未记录"}</dd>
  </div>)}</dl>;
}

function pipelineText(flags) {
  if (!flags) return null;
  const stages = { do_golden: "Golden", do_atc: "转换", do_funcsim: "仿真", do_analyze: "AI 分析" };
  return Object.entries(stages).filter(([key]) => flags[key]).map(([, label]) => label).join("、") || "ONNX";
}

function precisionText(policy) {
  if (!policy?.default) return null;
  const { cosine_min, atol, rtol } = policy.default;
  const overrides = Object.keys(policy.outputs || {}).sort().map((name) => {
    const overrides = policy.outputs[name];
    return `${name}〔余弦 ${overrides.cosine_min ?? cosine_min}，绝对 ${overrides.atol ?? atol ?? "未设"}，相对 ${overrides.rtol ?? rtol ?? "未设"}〕`;
  });
  return [`余弦 ${cosine_min}，绝对 ${atol ?? "未设"}，相对 ${rtol ?? "未设"}`, ...overrides].join(" · ");
}

export function projectLink(result) {
  if (!result.url?.startsWith("https://")) return null;
  const url = new URL(result.url);
  if (url.hostname === "github.com") return url.href.replace(/\.git$/, "") + `/tree/${result.commit}/${result.path}`;
  return url.href;
}

async function request(path, options) {
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Git 操作失败");
  return data;
}

export function GitCaseDialog({ jobId, cases = [], onClose }) {
  const dialog = useRef(null);
  const inFlight = useRef(false);
  const [selected, setSelected] = useState(() => new Set(cases.map((row) => row.caseId)));
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);
  const [query, setQuery] = useState("");
  const [preview, setPreview] = useState(null);
  const [restoreProject, setRestoreProject] = useState(null);
  const [useArchived, setUseArchived] = useState(false);
  const [includeFailureEvidence, setIncludeFailureEvidence] = useState(false);
  useLayoutEffect(() => { dialog.current.showModal(); }, []);
  useEffect(() => {
    const controller = new AbortController();
    request(jobId ? "/api/settings" : "/api/git-cases/projects", { signal: controller.signal })
      .then((response) => setData(jobId ? response.git_cases || {} : response))
      .catch((e) => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [jobId]);

  const submit = async (id, action) => {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(id);
    setError("");
    setResult(null);
    try {
      const path = "/api/git-cases/projects/" + encodeURIComponent(id) + "/" + action;
      const body = jobId ? { case_ids: [...selected], include_failure_evidence: includeFailureEvidence,
        preview_token: action === "upload" ? preview?.preview_token : undefined }
        : { use_archived_environment: useArchived };
      const response = await request(path, { method: "POST",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      if (action === "preview") setPreview(response);
      if (action === "upload") { setResult(response); setPreview(null); }
      if (action === "restore") { dialog.current.close(); route("/jobs/" + response.job_id); }
    } catch (e) {
      setError(e.message);
      if (action === "upload") setPreview(null);
    } finally {
      inFlight.current = false;
      setBusy("");
    }
  };
  const search = query.trim().toLowerCase();
  const shown = cases.filter((row) => `${row.name} ${row.intent}`.toLowerCase().includes(search));
  const projects = data?.projects?.filter((item) => `${item.prompt} ${item.job_id}`.toLowerCase().includes(search));
  const changeSelection = (rows, checked) => {
    setPreview(null);
    setResult(null);
    setSelected((previous) => {
    const next = new Set(previous);
    for (const row of rows) {
      if (checked) next.add(row.caseId);
      else next.delete(row.caseId);
    }
    return next;
    });
  };
  const canUseArchived = restoreProject?.environment &&
    (!restoreProject.environment.pipeline?.do_atc || data.available_targets?.[restoreProject.environment.soc]);

  return createPortal(<dialog class="job-action-dialog git-case-dialog" ref={dialog} onClose={onClose}
    onCancel={(event) => { if (inFlight.current) event.preventDefault(); }} aria-labelledby="git-case-title">
    <header>
      <h2 id="git-case-title">{jobId ? "上传用例到 Git" : "从 Git 恢复用例"}</h2>
      <button type="button" class="btn" disabled={!!busy} onClick={() => dialog.current.close()}>关闭</button>
    </header>
    <div class="job-action-body">
      {jobId && data?.url && <>
        <p class="git-destination mono">{data.url} · {data.branch}</p>
        <p class="dim">归档所选用例的规格、阶段结论及可复现的模型文件。</p>
        <input type="search" aria-label="搜索待上传用例" placeholder="搜索用例名称或验证意图"
          value={query} onInput={(e) => setQuery(e.target.value)} />
        <label class="git-case-select">
          <input type="checkbox" checked={shown.length > 0 && shown.every((row) => selected.has(row.caseId))}
            disabled={!!busy || !shown.length} onChange={(e) => changeSelection(shown, e.target.checked)} />
          全选当前结果
        </label>
        <ul class="git-case-items">{shown.map((row) => <li key={row.caseId}>
          <label class="git-case-select">
            <input type="checkbox" checked={selected.has(row.caseId)} disabled={!!busy}
              onChange={(e) => changeSelection([row], e.target.checked)} />{row.name}
          </label>
        </li>)}</ul>
        {!shown.length && <p class="dim">没有匹配的用例。</p>}
        {cases.some((row) => row.status === "failed" && selected.has(row.caseId)) && <label class="git-case-select">
          <input type="checkbox" checked={includeFailureEvidence} disabled={!!busy} onChange={(e) => {
            setIncludeFailureEvidence(e.target.checked);
            setPreview(null);
            setResult(null);
          }} />随失败用例上传证据节选
        </label>}
        {preview ? <div class="git-preview">
          <strong>上传预览</strong>
          <p class="git-destination mono">{preview.path}</p>
          <ul class="git-case-items">{preview.cases.map((row) => <li class="git-project-row" key={row.case_id}>
            <div><strong>{row.name}</strong><ExecutionNote execution={row.execution} />
              {row.execution.failure_file_count > 0 && <small class="dim">{row.execution.failure_file_count} 份失败证据</small>}
            </div>
            <small class="tag">{CHANGE[row.change]}</small>
          </li>)}</ul>
          <button type="button" class="btn primary" disabled={!!busy} onClick={() => submit(jobId, "upload")}>
            {busy ? "正在上传…" : `确认上传（${selected.size}）`}
          </button>
        </div> : <button type="button" class="btn primary" disabled={!!busy || !selected.size} onClick={() => submit(jobId, "preview")}>
          {busy ? "正在预览…" : `预览上传（${selected.size}）`}
        </button>}
      </>}
      {jobId && data && !data.url && <p>请先在<a href="/settings">设置</a>中配置用例 Git 仓库。</p>}
      {!jobId && projects && !restoreProject && <>
        <p class="dim">工程 {data.project} · 分支 {data.branch}。恢复后可在任务页面启动执行。</p>
        <input type="search" aria-label="搜索仓库工程" placeholder="搜索原始需求或工程 ID"
          value={query} onInput={(e) => setQuery(e.target.value)} />
        <ul class="git-case-items">{projects.map((item) => <li key={item.job_id} class="git-project-row">
          <div><strong>{item.prompt.split("\n")[0]}</strong><small class="dim">{item.job_id} · {item.case_count} 个用例</small></div>
          <button type="button" class="btn tiny" disabled={!!busy} aria-label={`恢复工程 ${item.job_id}`}
            onClick={() => { setError(""); setRestoreProject(item); setUseArchived(false); }}>恢复用例</button>
        </li>)}</ul>
        {!projects.length && <p class="dim">{data.projects.length ? "没有匹配的工程。" : "这个分支还没有已上传的工程。"}</p>}
      </>}
      {!jobId && restoreProject && <>
        <p class="git-destination"><strong>{restoreProject.prompt.split("\n")[0]}</strong></p>
        <Environment source={restoreProject.environment} local={data.local_environment} />
        {canUseArchived && <label class="git-case-select">
          <input type="checkbox" checked={useArchived} disabled={!!busy}
            onChange={(e) => setUseArchived(e.target.checked)} />
          沿用归档的 SoC、验证阶段和精度阈值
        </label>}
        {useArchived && restoreProject.environment.pipeline?.do_atc && <p class="dim git-destination">
          模型转换镜像 {data.available_targets[restoreProject.environment.soc]}
        </p>}
        <div class="section-actions">
          <button type="button" class="btn" disabled={!!busy} onClick={() => { setRestoreProject(null); setError(""); }}>返回工程列表</button>
          <button type="button" class="btn primary" disabled={!!busy} onClick={() => submit(restoreProject.job_id, "restore")}>
            {busy ? "正在恢复…" : "确认恢复"}
          </button>
        </div>
      </>}
      {!data && !error && <p role="status">正在加载…</p>}
      {error && <div class="err" role="alert">{error}</div>}
      {!jobId && !data && error && <a class="btn" href="/settings">打开设置</a>}
      {result && <p class="git-destination" role="status">{result.changed ? `已上传 ${result.case_count} 个用例` : "仓库已包含相同用例"} · {result.path} · {result.commit.slice(0, 8)}
        {projectLink(result) && <> · <a href={projectLink(result)} target="_blank" rel="noreferrer">查看仓库工程</a></>}</p>}
    </div>
  </dialog>, document.body);
}
