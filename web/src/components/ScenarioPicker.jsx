import { createPortal } from "preact/compat";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";

const SCOPE_LABELS = { general: "通用场景", operator: "算子种类" };
const scopeOf = (scenario) => scenario?.scope || (scenario?.operators?.length ? "operator" : "general");
const categoryOf = (scenario) => scenario?.category || "自定义";

export function ScenarioPicker({ enabled, onToggle, harness = false, standalone = false }) {
  const [scenarios, setScenarios] = useState(null);
  const dialog = useRef(null);
  const [editing, setEditing] = useState(false);
  const [viewId, setViewId] = useState(null);
  const [name, setName] = useState("");
  const [scope, setScope] = useState("general");
  const [category, setCategory] = useState("自定义");
  const [query, setQuery] = useState("");
  const [platformFilter, setPlatformFilter] = useState("");
  const [verificationFilter, setVerificationFilter] = useState("");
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
  const Browser = standalone ? "div" : "details";
  const categories = [...new Set((scenarios || []).filter((scenario) => scopeOf(scenario) === scope).map(categoryOf))];
  const platforms = [...new Set(["Hi3519DV500", "Hi3516CV610", ...(scenarios || []).flatMap((scenario) =>
    [...(scenario.targets || []), ...(scenario.evidence || []).map((item) => item.soc)])])];
  const filter = query.trim().toLocaleLowerCase();
  const grouped = { general: new Map(), operator: new Map() };
  for (const scenario of scenarios || []) {
    const section = scopeOf(scenario);
    const group = categoryOf(scenario);
    if (![SCOPE_LABELS[section], group, scenario.name, scenario.expected, ...(scenario.operators || []), ...scenario.prompts]
      .some((value) => value?.toLocaleLowerCase().includes(filter))) continue;
    if (platformFilter && scenario.targets?.length && !scenario.targets.includes(platformFilter)
      && !scenario.evidence?.some((item) => item.soc === platformFilter)) continue;
    if (verificationFilter === "evidence" && !scenario.evidence?.some((item) => !platformFilter || item.soc === platformFilter)) continue;
    if (verificationFilter === "draft" && (scenario.validation === "verified" || scenario.planning_enabled === false
      || scenario.evidence?.some((item) => !platformFilter || item.soc === platformFilter))) continue;
    if (verificationFilter === "reference" && scenario.planning_enabled !== false) continue;
    if (!grouped[section].has(group)) grouped[section].set(group, []);
    grouped[section].get(group).push(scenario);
  }

  useLayoutEffect(() => {
    if (showing && dialog.current && !dialog.current.open) dialog.current.showModal();
  }, [showing]);

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/scenarios", { signal: controller.signal }).then((r) => {
      if (!r.ok) throw new Error();
      return r.json();
    }).then(setScenarios).catch((e) => {
      if (e.name !== "AbortError") setError("无法加载测试知识库");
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
    setScope(scopeOf(scenario));
    setCategory(categoryOf(scenario));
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
          name: name.trim(), scope, category: category.trim(), prompts: prompts.map((p) => p.trim()).filter(Boolean),
          version: revision?.version, source, targets, operators: parseList(operators),
          toolkits: parseList(toolkits), expected, validation,
        }),
      });
      const result = await r.json();
      if (!r.ok) throw new Error(typeof result.detail === "string" ? result.detail : "请检查场景名称和 Prompt");
      setScenarios((current) => revision ? current.map((s) => s.id === result.id ? result : s)
        : [...(current || []), result]);
      if (!revision) setQuery(result.name);
      if (revision) setVersions((current) => ({ ...current, [revision.id]: undefined }));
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
    <section class={"task-panel scenario-picker" + (standalone ? " card knowledge-standalone" : "")}>
      <div class="section-actions">
        <h2>{standalone ? "分类目录" : "测试知识库"}</h2>
        <button type="button" class="btn tiny" disabled={scenarios === null}
          aria-haspopup="dialog" onClick={() => edit()}>增加子场景</button>
      </div>
      {!standalone && <><label class="knowledge-toggle">
        <input type="checkbox" checked={enabled} onChange={(event) => onToggle(event.target.checked)} />
        使用测试知识库
      </label>
      <p class="dim">{harness ? "由 AI 按需求为 Conv 规格匹配测试点。" : "由 AI 按任务需求挑选适用测试点，再拆解用例。"}</p></>}
      <Browser class="knowledge-browser">
        {!standalone && <summary>浏览知识库</summary>}
      {scenarios && <div class="knowledge-controls">
        <input aria-label="搜索测试知识库" type="search" placeholder="搜索算子、类别或测试点"
          value={query} onInput={(e) => setQuery(e.target.value)} />
        {standalone && <div class="knowledge-filters">
          <label>平台<select aria-label="平台" value={platformFilter} onChange={(e) => setPlatformFilter(e.target.value)}>
            <option value="">全部平台</option>{platforms.map((target) => <option key={target}>{target}</option>)}
          </select></label>
          <label>验证状态<select aria-label="验证状态" value={verificationFilter} onChange={(e) => setVerificationFilter(e.target.value)}>
            <option value="">全部状态</option><option value="evidence">有平台实测样本</option>
            <option value="draft">待平台验证</option><option value="reference">仅供参考</option>
          </select></label>
        </div>}
      </div>}
      {scenarios && <div class="scenario-list">
        {Object.entries(grouped).filter(([, groups]) => groups.size).map(([section, groups]) => (
          <section class="knowledge-section" key={section} aria-label={SCOPE_LABELS[section]}>
            <h3>{SCOPE_LABELS[section]}</h3>
            {[...groups].map(([group, entries], index) => (
              <details class="knowledge-category" key={group} open={index === 0 || !!filter || !!platformFilter || !!verificationFilter}>
                <summary><span>{group}</span><small class="dim">{entries.reduce((sum, item) => sum + item.prompts.length, 0)} 个测试点</small></summary>
                <div class="knowledge-entries">{entries.map((scenario) => (
                  <div class="scenario-row" key={scenario.id}>
                    <div class="knowledge-entry-name">
                      <span>{scenario.name}</span>
                      {scenario.planning_enabled === false && <small class="dim"> · 仅供参考</small>}
                      {!!scenario.evidence?.length && <small class="dim"> · 有实测样本</small>}
                      {section === "operator" && !!scenario.operators?.length &&
                        <small class="knowledge-operators dim">{scenario.operators.join(" · ")}</small>}
                    </div>
                    <button type="button" class="btn tiny" aria-haspopup="dialog"
                      aria-label={`查看 ${scenario.name} 的测试点`}
                      onClick={() => {
                        if (!busy) { setDialogError(""); setViewId(scenario.id); }
                      }}>
                      {scenario.prompts.length} 个测试点 · v{scenario.version || 1}
                    </button>
                  </div>
                ))}</div>
              </details>
            ))}
          </section>
        ))}
        {!grouped.general.size && !grouped.operator.size && <p class="dim">没有匹配的子场景。</p>}
      </div>}
      </Browser>
      {error && <div class="err" role="alert">{error}</div>}
      {showing && createPortal(
        <dialog ref={dialog} class="scenario-dialog" aria-labelledby="scenario-dialog-title" onClose={clearDialog}>
          <header class="section-actions scenario-dialog-header">
            <h2 id="scenario-dialog-title">{editing ? (revision ? "编辑子场景" : "增加子场景") : viewing.name}</h2>
            <button type="button" class="btn" aria-label="关闭知识库详情" onClick={() => dialog.current.close()}>关闭</button>
          </header>
          {editing ? <form class="scenario-dialog-content scenario-editor" onSubmit={save}>
            <label>场景名称<input required maxLength={100} value={name} onInput={(e) => setName(e.target.value)} /></label>
            <label>场景分区<select value={scope} onChange={(e) => { setScope(e.target.value); setCategory("自定义"); }}>
              {Object.entries(SCOPE_LABELS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
            </select></label>
            <label>所属类别<input required maxLength={100} list="knowledge-category-options"
              value={category} onInput={(e) => setCategory(e.target.value)} /></label>
            <datalist id="knowledge-category-options">{categories.map((item) => <option key={item} value={item} />)}</datalist>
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
              <button type="submit" class="btn primary" disabled={busy || !name.trim() || !category.trim() || !prompts.some((p) => p.trim())}>保存场景</button>
            </div>
            {dialogError && <div class="err" role="alert">{dialogError}</div>}
          </form> : <div class="scenario-dialog-content">
              <p class="dim">{SCOPE_LABELS[scopeOf(viewing)]} / {categoryOf(viewing)}</p>
              <ol>{viewing.prompts.map((prompt, i) => <li key={i}>{prompt}</li>)}</ol>
              {viewing.source && <p class="dim">{viewing.source}</p>}
              {!!viewing.targets?.length && <p class="dim">{viewing.targets.join("、")}</p>}
              {!!viewing.operators?.length && <p>适用算子 {viewing.operators.join("、")}</p>}
              {!!viewing.toolkits?.length && <p>ATC 工具链 {viewing.toolkits.join("、")}</p>}
              {viewing.expected && <p>预期结果 · {viewing.expected}</p>}
              {!!viewing.evidence?.length && <div>
                <strong>代表样本实测</strong>
                <ul>{viewing.evidence.map((item) => <li key={item.soc}>
                  <a class="case-name" href={`/jobs/${item.job_id}/cases/${item.case_id}?attempt=${item.attempt}&stage=compare`}>
                    查看 {item.soc} 的精度结果
                  </a>
                </li>)}</ul>
              </div>}
              <p>{viewing.planning_enabled === false ? "仅供参考 · 等待执行能力" :
                viewing.validation === "verified" ? "已验证" : "待平台验证 · 可用于任务规划"}</p>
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
