import { createPortal } from "preact/compat";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";

export function ScenarioPicker({ selected, onSelect, harness = false }) {
  const [scenarios, setScenarios] = useState(null);
  const dialog = useRef(null);
  const [editing, setEditing] = useState(false);
  const [viewId, setViewId] = useState(null);
  const [name, setName] = useState("");
  const [prompts, setPrompts] = useState([""]);
  const [revision, setRevision] = useState(null);
  const [source, setSource] = useState("");
  const [targets, setTargets] = useState([]);
  const [operators, setOperators] = useState("");
  const [toolkits, setToolkits] = useState("");
  const [expected, setExpected] = useState("");
  const [validation, setValidation] = useState("draft");
  const [versions, setVersions] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [dialogError, setDialogError] = useState("");
  const viewing = scenarios?.find((scenario) => scenario.id === viewId);
  const showing = editing || !!viewing;

  useLayoutEffect(() => {
    if (showing && dialog.current && !dialog.current.open) dialog.current.showModal();
  }, [showing]);

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/scenarios", { signal: controller.signal }).then((r) => {
      if (!r.ok) throw new Error();
      return r.json();
    }).then(setScenarios).catch((e) => {
      if (e.name !== "AbortError") setError("无法加载测试场景");
    });
    return () => controller.abort();
  }, []);

  const loadHistory = async (id) => {
    setDialogError("");
    try {
      const response = await fetch("/api/scenarios/" + id + "/versions");
      if (!response.ok) throw new Error("无法加载场景历史");
      const data = await response.json();
      setVersions((current) => ({ ...current, [id]: data }));
    } catch (e) {
      setDialogError(e.message);
    }
  };

  const edit = (scenario = null) => {
    if (busy) return;
    setRevision(scenario);
    setName(scenario?.name || "");
    setPrompts(scenario?.prompts || [""]);
    setSource(scenario?.source || "");
    setTargets(scenario?.targets || []);
    setOperators((scenario?.operators || []).join(","));
    setToolkits((scenario?.toolkits || []).join(","));
    setExpected(scenario?.expected || "");
    setValidation(scenario?.validation || "draft");
    setDialogError("");
    setEditing(true);
  };

  const save = async (e) => {
    e.preventDefault();
    e.stopPropagation();
    if (busy || !name.trim() || !prompts.some((prompt) => prompt.trim())) return;
    setBusy(true);
    setDialogError("");
    try {
      const parseList = (value) => value.split(/[,，]/).map((part) => part.trim()).filter(Boolean);
      const r = await fetch(revision ? "/api/scenarios/" + revision.id : "/api/scenarios", {
        method: revision ? "PUT" : "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: name.trim(), prompts: prompts.map((p) => p.trim()).filter(Boolean),
          version: revision?.version, source, targets, operators: parseList(operators),
          toolkits: parseList(toolkits), expected, validation,
        }),
      });
      const result = await r.json();
      if (!r.ok) throw new Error(typeof result.detail === "string" ? result.detail : "请检查场景名称和 Prompt");
      setScenarios((current) => revision ? current.map((s) => s.id === result.id ? result : s)
        : [...(current || []), result]);
      const scoped = result.targets?.length || result.operators?.length || result.toolkits?.length;
      if (!revision && (harness || !scoped) && selected.length < 8) onSelect([...selected, result.id]);
      if (revision) setVersions((current) => ({ ...current, [revision.id]: undefined }));
      if (revision && selected.includes(result.id)) onSelect([...selected]);
      dialog.current?.close();
    } catch (e) {
      setDialogError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const clearDialog = () => {
    setEditing(false);
    setViewId(null);
    setDialogError("");
  };

  return (
    <section class="task-panel scenario-picker">
      <div class="section-actions">
        <h2>测试场景</h2>
        <button type="button" class="btn tiny" disabled={scenarios === null}
          aria-haspopup="dialog" onClick={() => edit()}>增加场景</button>
      </div>
      {scenarios && <div class="scenario-list">
        {scenarios.map((scenario) => {
          const checked = selected.includes(scenario.id);
          const limited = !harness && (scenario.targets?.length || scenario.operators?.length || scenario.toolkits?.length);
          return (
            <div class="scenario-row" key={scenario.id}>
              <label>
                <input type="checkbox" checked={checked} disabled={!checked && (limited || selected.length >= 8)}
                  onChange={() => onSelect(checked ? selected.filter((id) => id !== scenario.id) : [...selected, scenario.id])} />
                <span>{scenario.name}{!!limited && <small class="dim">在 Conv 泛化中按适用条件选择</small>}</span>
              </label>
              <button type="button" class="btn tiny" aria-haspopup="dialog"
                onClick={() => {
                  if (!busy) { setDialogError(""); setViewId(scenario.id); }
                }}>
                {scenario.prompts.length} 条 Prompt · v{scenario.version || 1}
              </button>
            </div>
          );
        })}
      </div>}
      {selected.length >= 8 && <span class="dim">每个任务最多选择 8 个场景。</span>}
      {error && <div class="err" role="alert">{error}</div>}
      {showing && createPortal(
        <dialog ref={dialog} class="scenario-dialog" aria-labelledby="scenario-dialog-title" onClose={clearDialog}>
          <header class="section-actions scenario-dialog-header">
            <h2 id="scenario-dialog-title">{editing ? (revision ? "编辑场景" : "增加场景") : viewing.name}</h2>
            <button type="button" class="btn" aria-label="关闭测试场景" onClick={() => dialog.current.close()}>关闭</button>
          </header>
          {editing ? <form class="scenario-dialog-content scenario-editor" onSubmit={save}>
            <label>场景名称<input required maxLength={100} value={name} onInput={(e) => setName(e.target.value)} /></label>
            {prompts.map((prompt, i) => (
              <div class="scenario-prompt" key={i}>
                <label>Prompt {i + 1}<textarea rows={2} maxLength={12000} value={prompt}
                  onInput={(e) => setPrompts(prompts.map((p, index) => index === i ? e.target.value : p))} /></label>
                {prompts.length > 1 && <button type="button" class="btn tiny"
                  onClick={() => setPrompts(prompts.filter((_, n) => n !== i))}>移除</button>}
              </div>
            ))}
            <details>
              <summary>适用条件与来源</summary>
              <div class="task-form">
                <label>知识来源<input value={source} maxLength={500} onInput={(e) => setSource(e.target.value)} /></label>
                <label>适用平台<select aria-label="场景适用平台" value={targets.join(",")} onChange={(e) => setTargets(e.target.value ? e.target.value.split(",") : [])}>
                  <option value="">通用</option><option>Hi3516CV610</option><option>Hi3519DV500</option>
                  <option value="Hi3516CV610,Hi3519DV500">两平台</option>
                </select></label>
                <label>算子<input value={operators} placeholder="Conv,Relu" onInput={(e) => setOperators(e.target.value)} /></label>
                <label>ATC 工具链版本<input value={toolkits} onInput={(e) => setToolkits(e.target.value)} /></label>
                <label>预期结果<textarea value={expected} maxLength={1000} onInput={(e) => setExpected(e.target.value)} /></label>
                <label>验证状态<select value={validation} onChange={(e) => setValidation(e.target.value)}>
                  <option value="draft">待验证</option><option value="verified">已验证</option>
                </select></label>
              </div>
            </details>
            <div class="head-actions">
              <button type="button" class="btn" disabled={prompts.length >= 8}
                onClick={() => setPrompts([...prompts, ""])}>增加 Prompt</button>
              <button type="submit" class="btn primary" disabled={busy || !name.trim() || !prompts.some((p) => p.trim())}>保存场景</button>
            </div>
            {dialogError && <div class="err" role="alert">{dialogError}</div>}
          </form> : <div class="scenario-dialog-content">
              <ol>{viewing.prompts.map((prompt, i) => <li key={i}>{prompt}</li>)}</ol>
              {viewing.source && <p class="dim">{viewing.source}</p>}
              {!!viewing.targets?.length && <p class="dim">{viewing.targets.join("、")}</p>}
              {!!viewing.operators?.length && <p>适用算子 {viewing.operators.join("、")}</p>}
              {!!viewing.toolkits?.length && <p>ATC 工具链 {viewing.toolkits.join("、")}</p>}
              {viewing.expected && <p>预期结果 · {viewing.expected}</p>}
              <p>{viewing.validation === "verified" ? "已验证" : "待验证"}</p>
              <div class="section-actions">
                <button type="button" class="btn tiny" onClick={() => edit(viewing)}>编辑场景</button>
                <button type="button" class="btn tiny" onClick={() => loadHistory(viewing.id)}>查看历史版本</button>
              </div>
              {versions[viewing.id] && <ul>
                {versions[viewing.id].map((version) => <li key={version.version}>
                  <strong>v{version.version} · {version.name}</strong>
                  {version.source && <div class="dim">{version.source}</div>}
                  <ol>{version.prompts.map((prompt) => <li key={prompt}>{prompt}</li>)}</ol>
                </li>)}
              </ul>}
              {dialogError && <div class="err" role="alert">{dialogError}</div>}
          </div>}
        </dialog>, document.body)}
    </section>
  );
}
