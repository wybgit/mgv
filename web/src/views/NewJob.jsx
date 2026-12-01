import { useState } from "preact/hooks";
import { ScenarioPicker } from "../components/ScenarioPicker.jsx";
import { route } from "../store/router.jsx";

const TEMPLATES = {
  regression: [
    "验证目标：验证 Conv + Relu 能否完成编译、仿真与精度比对。",
    "模型：FP32，ONNX opset 13；输入 X 为 [1,3,8,8]。",
    "参数：Conv 权重 [4,3,3,3]，kernel 3×3、stride 1、pad 1、无偏置；接 Relu。",
    "输出：Y 为 [1,4,8,8]；只生成这一个用例。",
  ].join("\n"),
  variants: [
    "验证目标：泛化 Conv 参数，比较典型配置与边界配置。",
    "固定项：FP32、ONNX opset 13、输入 X 为 [1,3,8,8]、输出通道为 4。",
    "变化项：kernel 取 1×1 和 3×3，stride 取 1 和 2；每个用例只变化一个参数。",
    "约束：使用合法静态形状，保留实际模型输出；优先覆盖明确枚举值。",
  ].join("\n"),
};
export function NewJob() {
  const [prompt, setPrompt] = useState("");
  const [opts, setOpts] = useState({
    do_atc: true, do_funcsim: true, do_analyze: true, do_convert: true, do_golden: true,
    retry_budget: 3, soc: "Hi3519DV500",
  });
  const [scenarioIds, setScenarioIds] = useState([]);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const invalidPipeline = !opts.do_convert ? "新用例需要启用模型转换以生成 ONNX"
    : opts.do_funcsim && !opts.do_atc ? "指令仿真需要先启用 NPU 编译" : "";

  const submit = async () => {
    if (invalidPipeline) return;
    if (!prompt.trim()) { setErr("任务描述不能为空"); return; }
    setBusy(true); setErr("");
    try {
      const r = await fetch("/api/jobs", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt, options: opts, scenario_ids: scenarioIds }),
      });
      const result = await r.json();
      if (!r.ok) throw new Error(typeof result.detail === "string" ? result.detail : "请检查任务配置");
      route("/jobs/" + result.job_id);
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const chip = (k, label) => (
    <label class="chip">
      <input type="checkbox" checked={opts[k]} onChange={(e) => setOpts({ ...opts, [k]: e.target.checked })} />
      {label}
    </label>
  );

  return (
    <section>
      <header class="page-head"><h1>新建验证任务</h1></header>
      <div class="card form">
        <div class="section-actions">
          <label htmlFor="task-description">任务描述</label>
          {!prompt.trim() && <div class="head-actions">
            <button type="button" class="btn tiny" onClick={() => setPrompt(TEMPLATES.regression)}>使用固定模型模板</button>
            <button type="button" class="btn tiny" onClick={() => setPrompt(TEMPLATES.variants)}>使用参数泛化模板</button>
          </div>}
        </div>
        <textarea id="task-description" rows="6" maxLength={12000}
          placeholder="描述验证目标、模型结构、输入和所需输出。需要泛化时，写明固定项和要遍历的值。"
          value={prompt} onInput={(e) => setPrompt(e.target.value)} />
        <div class="row">
          <div>
            <label>目标 SoC（记录）</label>
            <select value={opts.soc} onChange={(e) => setOpts({ ...opts, soc: e.target.value })}>
              <option>Hi3519DV500</option>
              <option>Hi3516DV500</option>
            </select>
          </div>
          <div>
            <label htmlFor="retry-limit">每个用例的自动修复次数</label>
            <input id="retry-limit" type="number" min="0" max="10" step="1" value={opts.retry_budget}
              onInput={(e) => setOpts({ ...opts, retry_budget: +e.target.value })} />
            <small class="dim">首次执行之外的追加次数。生成、IR 校验、ONNX 转换或参考推理失败可触发修复。填 0 关闭。</small>
          </div>
        </div>
        <div class="chips">
          {chip("do_convert", "模型转换")}
          {chip("do_golden", "golden 推理")}
          {chip("do_atc", "NPU 编译")}
          {chip("do_funcsim", "指令仿真")}
          {chip("do_analyze", "执行结束后自动 AI 归因")}
        </div>
        {(opts.do_atc || opts.do_funcsim) && <p class="dim">MindCmd 镜像中的 oneclick 决定实际工具链目标；编译和仿真由同一次容器调用处理。</p>}
        {opts.do_funcsim && !opts.do_golden && <p class="dim">未启用 Golden 推理，流水线会跳过精度比对。</p>}
        {invalidPipeline && <p class="err" role="status">{invalidPipeline}</p>}
        <ScenarioPicker selected={scenarioIds} onSelect={setScenarioIds} />
        {err && <div class="err">{err}</div>}
        <button class="btn primary" disabled={busy || !!invalidPipeline} onClick={submit}>
          {busy ? "提交中…" : "提交任务"}
        </button>
      </div>
    </section>
  );
}
