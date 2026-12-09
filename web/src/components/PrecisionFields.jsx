export const DEFAULT_PRECISION = { cosine_min: "0.95", atol: "", rtol: "" };

const FIELDS = [
  ["cosine_min", "最低余弦相似度", 1, "0.95"],
  ["atol", "绝对容差", undefined, "可选"],
  ["rtol", "相对容差", undefined, "可选"],
];

export function precisionPayload(values) {
  const defaults = {};
  for (const [key, label, max] of FIELDS) {
    if (values[key] === "") continue;
    const value = Number(values[key]);
    if (!Number.isFinite(value) || value < 0 || (max != null && value > max)) {
      throw new Error(label + (max == null ? "须为非负数" : "须在 0 到 1 之间"));
    }
    defaults[key] = value;
  }
  return { version: 1, default: defaults };
}

export function PrecisionFields({ values, onChange, inheritPlatform = false }) {
  return (
    <details class="task-panel precision-options">
      <summary>精度判定规则</summary>
      <div class="row harness-budget">
        {FIELDS.map(([key, label, max, placeholder]) =>
          <div key={key}><label>{label}<input type="number" min="0" max={max} step="any"
            value={values[key]} placeholder={inheritPlatform && key === "cosine_min" ? "平台默认" : placeholder}
            onInvalid={(event) => { event.currentTarget.closest("details").open = true; }}
            onInput={(event) => onChange({ ...values, [key]: event.target.value })} /></label></div>)}
      </div>
      {inheritPlatform && <small class="dim">全部留空时使用平台精度规则。填写任意一项即为本任务设置独立规则。</small>}
      <small class="dim">填写容差后，每个元素的绝对误差上限为绝对容差加上相对容差乘以参考值的绝对值。</small>
    </details>
  );
}
