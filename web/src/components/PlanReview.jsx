import { useEffect, useState } from "preact/hooks";

async function fetchPlan(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "请检查选中的用例与结构化规格");
  return data;
}

function planFields(cases) {
  const contracts = cases.map((item) => item.contract).filter(Boolean);
  if (contracts.length !== cases.length || !contracts.length) return null;
  const fields = contracts.map((contract) => ({
    "Opset": contract.opset,
    "算子顺序": contract.nodes.map((node) => node.op).join(" → "),
    "输入": contract.inputs.map((t) => `${t.name} [${t.shape.join(",")}] ${t.dtype}`).join("、"),
    "输出": contract.outputs.map((t) => `${t.name} [${t.shape.join(",")}] ${t.dtype}`).join("、"),
    "算子参数": JSON.stringify(contract.nodes.map((node) => node.attrs)),
  }));
  const rows = Object.entries(fields[0]).map(([label, value]) => ({
    label, value, fixed: fields.every((item) => item[label] === value),
  }));
  return {
    fixed: rows.filter((item) => item.fixed),
    varying: rows.filter((item) => !item.fixed).map((item) => item.label),
  };
}

export function PlanReview({ jobId }) {
  const path = `/api/jobs/${jobId}/plan-review`;
  const [cases, setCases] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [loadedVersion, setLoadedVersion] = useState(0);
  const [submitted, setSubmitted] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    fetchPlan(path, { signal: controller.signal }).then(({ cases }) => {
      if (!controller.signal.aborted) setCases(cases.map((item) => ({
        ...item, selected: true, specification: item.contract ? JSON.stringify(item.contract, null, 2) : "",
      })));
    }).catch((e) => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [path, loadedVersion]);
  const update = (id, value) => setCases((items) => items.map((item) => item.case_id === id ? { ...item, ...value } : item));
  const selected = cases?.filter((item) => item.selected) || [];
  const edited = selected.some((item) => item.specification !== (item.contract ? JSON.stringify(item.contract, null, 2) : ""));
  const fields = edited ? null : planFields(selected);
  const approve = async () => {
    if (busy || submitted) return;
    setError("");
    setBusy(true);
    try {
      const payload = selected.map((item) => {
        let contract = null;
        if (item.specification.trim()) {
          try { contract = JSON.parse(item.specification); }
          catch { throw new Error(item.name + " 的结构化规格不是有效 JSON"); }
        }
        return { case_id: item.case_id, rebuild_prompt: item.rebuild_prompt.trim(), contract };
      });
      await fetchPlan(path + "/approve", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cases: payload }) });
      setSubmitted(true);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  return <section class="card task-panel plan-review">
    <div class="section-actions"><h2>审查测试计划</h2>
      {cases && <span class="dim">{selected.length} / {cases.length} 个用例</span>}
    </div>
    {!cases && !error && <p role="status">正在加载候选用例…</p>}
    {!cases && !!error && <button type="button" class="btn" onClick={() => {
      setError(""); setLoadedVersion((value) => value + 1);
    }}>重新加载计划</button>}
    <p class="dim">核对原始需求，选择首轮要运行的用例。编辑 Prompt 时可同步修改结构化规格。</p>
    {fields && <dl class="plan-review-summary">
      {fields.fixed.length > 0 && <div><dt>候选用例共同项</dt>
        <dd>{fields.fixed.map((item) => `${item.label} ${item.value}`).join(" · ")}</dd></div>}
      {fields.varying.length > 0 && <div><dt>候选用例变化项</dt><dd>{fields.varying.join("、")}</dd></div>}
    </dl>}
    {cases?.map((item) => <div class="plan-review-case" key={item.case_id}>
      <label class="git-case-select">
        <input type="checkbox" checked={item.selected} disabled={busy || submitted}
          onChange={(e) => update(item.case_id, { selected: e.target.checked })} />
        <strong>{item.name}</strong>
      </label>
      <p>{item.intent}</p>
      {!item.specification.trim() && <small class="dim">无结构化规格可核对</small>}
      {!!item.contract?.checks?.length && <ul>{item.contract.checks.map((check) => <li key={check}>{check}</li>)}</ul>}
      <details><summary>查看或编辑用例规格</summary>
        <label>生成 Prompt<textarea value={item.rebuild_prompt} rows={5} maxLength={65536} disabled={busy || submitted}
          onInput={(e) => update(item.case_id, { rebuild_prompt: e.target.value })} /></label>
        <label>结构化规格<textarea value={item.specification} rows={7} disabled={busy || submitted}
          onInput={(e) => update(item.case_id, { specification: e.target.value })} /></label>
      </details>
    </div>)}
    {!!error && <p class="err" role="alert">{error}</p>}
    {cases && <button type="button" class="btn primary" disabled={busy || submitted || !selected.length ||
      selected.some((item) => !item.rebuild_prompt.trim())} onClick={approve}>
      {submitted ? "已提交执行…" : busy ? "正在启动…" : `确认执行（${selected.length}）`}
    </button>}
  </section>;
}
