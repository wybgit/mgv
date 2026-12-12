import { useState } from "preact/hooks";

export function CaseSupplement({ jobId, scenarios, executing, onApplied }) {
  const [open, setOpen] = useState(false);
  const [prompt, setPrompt] = useState("");
  const [preview, setPreview] = useState(null);
  const [selected, setSelected] = useState([]);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const request = async (action, body) => {
    setBusy(action);
    setError("");
    try {
      const r = await fetch("/api/jobs/" + jobId + "/supplement/" + action, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const result = await r.json();
      if (!r.ok) {
        if (r.status === 409 && action === "apply") setPreview(null);
        throw new Error(typeof result.detail === "string" ? result.detail : "请检查补充要求");
      }
      if (action === "preview") {
        setPreview(result);
        setSelected([]);
      } else {
        setPreview(null);
        setSelected([]);
        setPrompt("");
        setOpen(false);
        onApplied();
      }
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy("");
    }
  };

  return (
    <section class="card task-panel">
      <div class="section-actions">
        <h2>用例补充</h2>
        <button type="button" class="btn" aria-expanded={open} disabled={executing && !open}
          onClick={() => setOpen(!open)}>{open ? "收起" : "添加子任务"}</button>
      </div>
      {open && (
        <>
          {scenarios.length > 0 && <p class="dim">沿用测试知识库 · {scenarios.map((scenario) => scenario.name).join("、")}</p>}
          <form class="task-form" onSubmit={(e) => {
            e.preventDefault();
            request("preview", { prompt: prompt.trim() });
          }}>
            <label>新增用例描述<textarea rows={3} maxLength={12000} required
              placeholder="例如：沿用当前卷积结构，补测通道数为 1 和步长为 2 的用例"
              value={prompt} disabled={!!busy} onInput={(e) => {
                setPrompt(e.target.value);
                setPreview(null);
                setSelected([]);
              }} /></label>
            <button type="submit" class="btn" disabled={!prompt.trim() || !!busy || executing}>
              {busy === "preview" ? "正在生成候选…" : "预览候选用例"}
            </button>
          </form>
          {preview && (preview.candidates.length ? (
            <div class="supplement-preview">
              <div class="supplement-candidates job-reading-region" role="region" aria-label="候选用例" tabIndex={0}>
              {preview.candidates.map((item, index) => (
                <div class="scenario-row" key={item.display_name}>
                  <label>
                    <input type="checkbox" checked={selected.includes(index)} disabled={!!busy}
                      onChange={(e) => setSelected(e.target.checked ? [...selected, index] : selected.filter((n) => n !== index))} />
                    <span>{item.display_name}</span>
                  </label>
                  <p>{item.intent}</p>
                  <p class="dim">补足缺口 · {item.gap || item.intent}</p>
                  <details><summary>生成 Prompt</summary><pre class="case-prompt-history">{item.rebuild_prompt}</pre></details>
                </div>
              ))}
              </div>
              <button type="button" class="btn primary" disabled={!selected.length || !!busy || executing}
                onClick={() => request("apply", { token: preview.token, indexes: selected })}>
                {busy === "apply" ? "正在加入…" : "加入并执行（" + selected.length + "）"}
              </button>
            </div>
          ) : <p class="dim">没有发现可补充的用例。</p>)}
          {error && <div class="err" role="alert">{error}</div>}
        </>
      )}
    </section>
  );
}
