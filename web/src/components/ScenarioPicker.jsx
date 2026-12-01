import { useEffect, useState } from "preact/hooks";

export function ScenarioPicker({ selected, onSelect }) {
  const [scenarios, setScenarios] = useState(null);
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState("");
  const [prompts, setPrompts] = useState([""]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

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

  const save = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const r = await fetch("/api/scenarios", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: name.trim(), prompts: prompts.map((p) => p.trim()).filter(Boolean) }),
      });
      const result = await r.json();
      if (!r.ok) throw new Error(typeof result.detail === "string" ? result.detail : "请检查场景名称和 Prompt");
      setScenarios((current) => [...(current || []), result]);
      if (selected.length < 8) onSelect([...selected, result.id]);
      setEditing(false);
      setName("");
      setPrompts([""]);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section class="task-panel scenario-picker">
      <div class="section-actions">
        <h2>测试场景</h2>
        <button type="button" class="btn tiny" disabled={scenarios === null} aria-expanded={editing}
          onClick={() => { setEditing(!editing); setError(""); }}>增加场景</button>
      </div>
      {scenarios && <div class="scenario-list">
        {scenarios.map((scenario) => {
          const checked = selected.includes(scenario.id);
          return (
            <div class="scenario-row" key={scenario.id}>
              <label>
                <input type="checkbox" checked={checked} disabled={!checked && selected.length >= 8}
                  onChange={() => onSelect(checked ? selected.filter((id) => id !== scenario.id) : [...selected, scenario.id])} />
                {scenario.name}
              </label>
              <details><summary>{scenario.prompts.length} 条 Prompt</summary>
                <ol>{scenario.prompts.map((prompt, i) => <li key={i}>{prompt}</li>)}</ol>
              </details>
            </div>
          );
        })}
      </div>}
      {selected.length >= 8 && <span class="dim">每个任务最多选择 8 个场景。</span>}
      {editing && (
        <form class="task-form" onSubmit={save}>
          <label>场景名称<input required maxLength={100} value={name} onInput={(e) => setName(e.target.value)} /></label>
          {prompts.map((prompt, i) => (
            <div class="scenario-prompt" key={i}>
              <label>Prompt {i + 1}<textarea rows={2} maxLength={12000} value={prompt}
                onInput={(e) => setPrompts(prompts.map((p, index) => index === i ? e.target.value : p))} /></label>
              {prompts.length > 1 && <button type="button" class="btn tiny"
                onClick={() => setPrompts(prompts.filter((_, n) => n !== i))}>移除</button>}
            </div>
          ))}
          <div class="head-actions">
            <button type="button" class="btn" disabled={prompts.length >= 8}
              onClick={() => setPrompts([...prompts, ""])}>增加 Prompt</button>
            <button type="submit" class="btn primary" disabled={busy || !name.trim() || !prompts.some((p) => p.trim())}>保存场景</button>
          </div>
        </form>
      )}
      {error && <div class="err" role="alert">{error}</div>}
    </section>
  );
}
