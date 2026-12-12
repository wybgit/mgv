import { useEffect, useRef, useState } from "preact/hooks";
import { DEFAULT_PRECISION, PrecisionFields, precisionPayload } from "../components/PrecisionFields.jsx";
import { OnnxSeedForm } from "../components/OnnxSeedForm.jsx";
import { ScenarioPicker } from "../components/ScenarioPicker.jsx";
import { route } from "../store/router.jsx";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { Input } from "@/components/ui/input";
import "./NewJob.css";

const TEMPLATES = {
  regression: [
    "验证目标：验证 Conv + Relu 能否完成模型转换、仿真与精度比对。",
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
const DEFAULT_PLATFORMS = ["Hi3519DV500", "Hi3516CV610"];

export function NewJob() {
  const [prompt, setPrompt] = useState("");
  const [seed, setSeed] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [opts, setOpts] = useState({
    do_atc: true, do_funcsim: true, do_analyze: true, do_convert: true, do_golden: true,
    mode: "full_auto", retry_budget: 3, soc: "Hi3519DV500",
  });
  const [precision, setPrecision] = useState({ ...DEFAULT_PRECISION, cosine_min: "" });
  const [useKnowledge, setUseKnowledge] = useState(false);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [platforms, setPlatforms] = useState(DEFAULT_PLATFORMS);
  const [platformError, setPlatformError] = useState(false);
  const [platformRequest, setPlatformRequest] = useState(0);
  const advanced = useRef(null);
  const stages = ["ONNX", opts.do_golden && "GT", opts.do_atc && "转换", opts.do_funcsim && "仿真",
    opts.do_funcsim && opts.do_golden && "精度比对", opts.do_analyze && "AI 分析"].filter(Boolean);

  useEffect(() => {
    const request = new AbortController();
    setPlatformError(false);
    fetch("/api/harness/platforms", { signal: request.signal }).then(async (response) => {
      if (!response.ok) throw new Error();
      const available = await response.json();
      if (!Array.isArray(available) || !available.length) throw new Error();
      if (request.signal.aborted) return;
      setPlatforms(available);
      setOpts((current) => available.includes(current.soc) ? current : { ...current, soc: available[0] });
    }).catch(() => {
      if (!request.signal.aborted) setPlatformError(true);
    });
    return () => request.abort();
  }, [platformRequest]);

  const submit = async (event) => {
    event.preventDefault();
    if (busy || uploading) return;
    if (!prompt.trim() && !seed) { setErr("请填写任务描述或上传 ONNX 模型"); return; }
    setBusy(true); setErr("");
    try {
      const options = { ...opts, retry_budget: Number(opts.retry_budget), use_platform_profile: true, use_knowledge_base: useKnowledge };
      if (opts.do_funcsim && opts.do_golden && Object.values(precision).some((value) => value !== "")) {
        options.precision = precisionPayload(precision);
      }
      const r = await fetch("/api/jobs", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          prompt: prompt.trim() || ("基于上传的 " + seed.name + " 模型结构生成并验证用例。"),
          options, seed_id: seed?.seed_id,
        }),
      });
      const result = await r.json();
      if (!r.ok) throw new Error(typeof result.detail === "string" ? result.detail : "请检查任务配置");
      route("/jobs/" + result.job_id + (options.mode === "full_auto" ? "/run" : ""));
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const chip = (key, label, locked = false) => (
    <label class="chip">
      <input type="checkbox" checked={opts[key]} disabled={busy || locked} onChange={(e) => {
        const checked = e.target.checked;
        setOpts((current) => ({
          ...current, [key]: checked,
          ...(key === "do_atc" && !checked ? { do_funcsim: false } : {}),
          ...(key === "do_funcsim" && checked ? { do_atc: true } : {}),
        }));
      }} />
      {label}
    </label>
  );

  return (
    <section class="new-job">
      <header class="page-head"><h1>新建验证任务</h1></header>
      <div class="form job-compose">
        <Card className="card compose-main">
          <div class="section-actions">
            <label htmlFor="task-description">任务描述</label>
            <div class="head-actions">
              <button type="button" class="btn tiny" disabled={busy}
                title="用模板替换当前任务描述" onClick={() => setPrompt(TEMPLATES.regression)}>使用固定模型模板</button>
              <button type="button" class="btn tiny" disabled={busy}
                title="用模板替换当前任务描述" onClick={() => setPrompt(TEMPLATES.variants)}>使用参数泛化模板</button>
            </div>
          </div>
          <Textarea id="task-description" rows="6" maxLength={12000}
            placeholder="描述验证目标、模型结构、输入和所需输出。需要泛化时，写明固定项和要遍历的值。"
            value={prompt} onInput={(e) => setPrompt(e.target.value)} />
          <small class="editor-count">{prompt.length.toLocaleString()} / 12,000</small>
          <OnnxSeedForm seed={seed} onSeed={setSeed} uploading={uploading} onUploading={setUploading} disabled={busy} />
          <ScenarioPicker enabled={useKnowledge} onToggle={setUseKnowledge} />
          <div class="compose-summary">
            <strong>本次执行</strong>
            <ol class="pipeline-preview">
              {[...(opts.mode === "full_auto" ? ["设计审核"] : []), ...stages].map(stage =>
                <li key={stage}>{stage}</li>)}
            </ol>
            {opts.do_atc && <small class="dim">使用 {opts.soc} 的镜像档案，执行时核对实际 SoC。</small>}
          </div>
        </Card>
        <Card as="form" className="card compose-options" onSubmit={submit} onInvalidCapture={() => {
          if (advanced.current) advanced.current.open = true;
        }}>
          <h2>执行配置</h2>
          <div class="compose-agent-options">
            <label htmlFor="execution-mode">任务模式</label>
            <select id="execution-mode" disabled={busy}
              value={opts.mode || "standard"}
              onChange={(event) => {
                const mode = event.currentTarget.value;
                setOpts((current) => ({ ...current, mode, review_before_run: false, ...(mode === "standard" ? { agent_backend: "configured", force_discussion: null } : {}) }));
              }}>
              <option value="standard">常规执行</option>
              <option value="full_auto">全自动 · Agent Harness</option>
            </select>
            {opts.mode === "full_auto" && <div class="row">
              <div>
                <label htmlFor="agent-backend">全流程模型后端</label>
                <select id="agent-backend" value={opts.agent_backend || "configured"}
                  onChange={(e) => setOpts({ ...opts, agent_backend: e.currentTarget.value })}>
                  <option value="configured">当前模型配置</option>
                  <option value="opencode">OpenCode</option>
                  <option value="claude">Claude Code</option>
                </select>
              </div>
              <div>
                <label htmlFor="discussion-rounds">最多讨论轮数</label>
                <select id="discussion-rounds" value={opts.max_discussion_rounds || 3}
                  onChange={(e) => setOpts({ ...opts, max_discussion_rounds: Number(e.currentTarget.value) })}>
                  {[1, 2, 3].map((n) => <option value={n} key={n}>{n}</option>)}
                </select>
              </div>
              <div>
                <label htmlFor="agent-review">设计审核</label>
                <select id="agent-review" value={opts.force_discussion == null ? "inherit" : opts.force_discussion ? "force" : "auto"}
                  onChange={(e) => setOpts({ ...opts, force_discussion: e.target.value === "inherit" ? null : e.target.value === "force" })}>
                  <option value="inherit">使用全局设置</option>
                  <option value="auto">按复杂度判断</option>
                  <option value="force">强制 A/B 讨论</option>
                </select>
              </div>
            </div>}
          </div>

          <div class="row">
            <div>
              <label htmlFor="standard-soc">目标 SoC</label>
              <select id="standard-soc" value={opts.soc} onChange={(e) => setOpts({ ...opts, soc: e.target.value })}>
                {platforms.map((target) => <option key={target}>{target}</option>)}
              </select>
              {platformError && <p class="dim" role="status">平台列表加载失败，仍可使用内置平台。{" "}
                <button type="button" class="btn tiny" onClick={() => setPlatformRequest((n) => n + 1)}>重新加载</button>
              </p>}
            </div>
          </div>
          <div class="compose-mode">
            <label>
              <input type="checkbox" aria-describedby="continuous-help" checked={!!opts.continuous} onChange={(e) => {
                const continuous = e.target.checked;
                setOpts((current) => ({ ...current, continuous, batch_limit: null,
                  ...(continuous ? { do_convert: true, do_golden: true, do_atc: true, do_funcsim: true } : {}) }));
              }} />持续泛化
            </label>
            <p id="continuous-help" class="dim">所有产物保留到任务删除。每批独立规划，讨论轮数按批计算。</p>
            {opts.continuous && <label>泛化批次
              <input aria-label="泛化批次" type="number" min="1" max="10000" placeholder="留空持续到手动停止"
                value={opts.batch_limit ?? ""} onInput={e => setOpts({...opts, batch_limit: e.target.value ? Number(e.target.value) : null})} />
            </label>}
          </div>
          <details class="compose-advanced" ref={advanced}>
            <summary>高级执行设置</summary>
            <div class="compose-advanced-body">
              <label htmlFor="retry-limit">每个用例的自动修复次数</label>
              <Input id="retry-limit" type="number" min="0" max="10" step="1" required value={opts.retry_budget}
                onInput={(e) => setOpts({ ...opts, retry_budget: e.target.value })} />
              <small class="dim">生成、IR 校验、ONNX 或 GT 失败后的追加次数。填 0 关闭。</small>
              <fieldset class="compose-stages">
                <legend>执行阶段</legend>
                <div class="chips">
                  {chip("do_convert", "生成 ONNX（必需）", true)}
                  {chip("do_golden", "golden 推理", !!opts.continuous)}
                  {chip("do_atc", "模型转换", !!opts.continuous)}
                  {chip("do_funcsim", "指令仿真", !!opts.continuous)}
                  {chip("do_analyze", "自动分析用例和任务结果")}
                </div>
              </fieldset>
              {opts.do_atc && !opts.do_funcsim && <p class="dim">MindCmd 一键流程仍会在镜像内运行仿真。关闭此阶段后，任务跳过仿真结果整理和精度比对。</p>}
              {opts.do_funcsim && !opts.do_golden && <p class="dim">未启用 Golden 推理，流水线会跳过精度比对。</p>}
              {opts.do_funcsim && opts.do_golden && <PrecisionFields values={precision} onChange={setPrecision} inheritPlatform />}
            </div>
          </details>
          <div class="compose-submit">
            {opts.mode !== "full_auto" && <label>
              <input type="checkbox" checked={!!opts.review_before_run} disabled={busy} onChange={(e) => {
                const review_before_run = e.target.checked;
                setOpts((current) => ({ ...current, review_before_run }));
              }} />执行前审查测试计划
            </label>}
            {err && <div class="err" role="alert">{err}</div>}
            <Button type="submit" className="btn primary" disabled={busy || uploading}>
              {busy ? "提交中…" : opts.review_before_run ? "生成测试计划" : opts.continuous ? "开始持续泛化" : "提交任务"}
            </Button>
          </div>
        </Card>
      </div>
    </section>
  );
}
