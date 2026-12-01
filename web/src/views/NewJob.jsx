import { useState } from "preact/hooks";
import { ScenarioPicker } from "../components/ScenarioPicker.jsx";
import { route } from "../store/router.jsx";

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
        <label>任务描述（自然语言，越具体越好）</label>
        <textarea rows="6" placeholder="例：Conv kernel 3x3 stride 1 输入 1x3x64x64 float32 级联 Relu"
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
            <label>失败重试预算</label>
            <input type="number" min="0" max="10" value={opts.retry_budget}
              onInput={(e) => setOpts({ ...opts, retry_budget: +e.target.value })} />
          </div>
        </div>
        <div class="chips">
          {chip("do_convert", "模型转换")}
          {chip("do_golden", "golden 推理")}
          {chip("do_atc", "NPU 编译")}
          {chip("do_funcsim", "指令仿真")}
          {chip("do_analyze", "AI 综合分析")}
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
