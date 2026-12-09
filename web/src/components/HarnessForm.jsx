import { useEffect, useRef, useState } from "preact/hooks";
import { ScenarioPicker } from "./ScenarioPicker.jsx";
import { DEFAULT_PRECISION, PrecisionFields, precisionPayload } from "./PrecisionFields.jsx";
import { route } from "../store/router.jsx";

const AXES = {
  resolutions: "输入分辨率（高 × 宽）", input_channels: "输入通道", output_channels: "输出通道",
  kernel_sizes: "卷积核边长", strides: "步长", dilations: "扩张率", groups: "分组", paddings: "填充",
};
const RESOLUTION_TEMPLATE = "验证 FP32 NCHW Conv 的 224×224 和 4K UHD 输入。输入、输出各 3 通道，卷积核为 1 或 3，步长为 1 或 2，使用 SAME 填充。";

async function post(path, payload) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "请检查测试描述和执行配置");
  return result;
}

function SubmissionReview({ image, images, included, excluded, selectedCount, targets, submitting }) {
  const target = targets.length > 0;
  const stages = ["DSL 生成与 IR 校验", "ONNX 生成与验收", "Golden 参考推理"];
  if (target) stages.push("模型转换", "指令仿真", "精度比对");

  return <section class="task-panel harness-review" aria-label="提交前核对">
    <h2>提交前核对</h2>
    <dl class="harness-metrics">
      <div>
        <dt>采用的场景</dt>
        <dd>{included || (selectedCount ? "无适用场景" : "未选择场景")}</dd>
      </div>
      {excluded && <div>
        <dt>未采用的场景</dt>
        <dd>{excluded}（适用条件不匹配）</dd>
      </div>}
      <div>
        <dt>执行后端</dt>
        <dd>{targets.join(" 和 ") || "本地 ONNX 和 GT"}</dd>
      </div>
      {target && <div>
        <dt>执行镜像</dt>
        <dd>{images ? Object.entries(images).map(([soc, label]) => <div key={soc}>{soc} · {label}</div>)
          : image || "所选平台的镜像档案"}</dd>
      </div>}
      <div>
        <dt>实际 SoC 核验</dt>
        <dd aria-live="polite">{target ? (submitting ? "正在提交并核验实际 SoC…" : "待提交时核验实际 SoC，匹配所选目标后执行。")
          : "本地执行无需 SoC 核验"}</dd>
      </div>
      <div class="harness-review-stages">
        <dt>启用阶段</dt>
        <dd>{stages.join(" → ")}</dd>
      </div>
    </dl>
  </section>;
}

export function HarnessForm({ initial }) {
  const [description, setDescription] = useState(initial.description);
  const [plan, setPlan] = useState(null);
  const [answer, setAnswer] = useState("");
  const [planInvalidated, setPlanInvalidated] = useState(false);
  const planningRevision = useRef(0);
  const [scenarioIds, setScenarioIds] = useState(initial.scenarioIds);
  const [targets, setTargets] = useState(initial.target ? [initial.target] : []);
  const [platforms, setPlatforms] = useState(null);
  const [platformError, setPlatformError] = useState(false);
  const [platformRequest, setPlatformRequest] = useState(0);
  const [activation, setActivation] = useState("");
  const [image, setImage] = useState("");
  const [rounds, setRounds] = useState("2");
  const [limit, setLimit] = useState("24");
  const [batch, setBatch] = useState("4");
  const [precision, setPrecision] = useState(null);
  const [roundTime, setRoundTime] = useState("1200");
  const [disk, setDisk] = useState("");
  const [retention, setRetention] = useState("all");
  const [pending, setPending] = useState("");
  const [error, setError] = useState("");
  const useAtc = targets.length > 0;
  const selectedGroup = targets.length > 1 ? targets : null;
  const singleTarget = targets.length === 1 ? targets[0] : null;

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/harness/platforms", { signal: controller.signal }).then((response) => {
      if (!response.ok) throw new Error();
      return response.json();
    }).then((items) => {
      if (controller.signal.aborted) return;
      setPlatforms(items);
      setTargets((current) => current.filter((soc) => items.includes(soc)));
    }).catch(() => { if (!controller.signal.aborted) setPlatformError(true); });
    return () => controller.abort();
  }, [platformRequest]);

  const included = plan?.scenarios?.map(({ name, version }) => name + " v" + version).join("、");
  const excluded = plan?.excluded_scenarios?.join("、");

  const invalidatePlan = () => {
    planningRevision.current += 1;
    if (plan || pending === "plan") setPlanInvalidated(true);
    setPlan(null);
    setAnswer("");
    setError("");
  };

  const updateDescription = (value) => {
    if (value === description) return;
    setDescription(value);
    invalidatePlan();
  };

  const submit = async (event) => {
    event.preventDefault();
    if (pending || !platforms) return;
    const revision = planningRevision.current;
    setError("");
    setPending(plan?.sweep ? "run" : "plan");
    try {
      if (!plan?.sweep) {
        const result = await post("/api/harness/plan", {
          description: plan?.session_id ? answer : description, session_id: plan?.session_id,
          target: singleTarget, targets: selectedGroup, scenario_ids: scenarioIds, activation: activation || null,
          image: singleTarget && image.trim() ? image.trim() : null,
        });
        if (revision !== planningRevision.current) return;
        setPlan(result);
        setPlanInvalidated(false);
        setAnswer("");
      } else {
        const run = await post("/api/harness/run", {
          description: plan.description,
          plan_id: plan.session_id,
          targets: selectedGroup,
          campaign: {
            sweep: plan.sweep, target: singleTarget, activation: activation || null, max_rounds: rounds ? Number(rounds) : null,
            max_cases: Number(limit), cases_per_round: Number(batch), retention,
            round_timeout_s: roundTime ? Number(roundTime) : null, max_disk_mb: disk ? Number(disk) : null,
          },
          options: { do_atc: useAtc, do_funcsim: useAtc, precision: useAtc && precision ? precisionPayload(precision) : null },
          image: singleTarget && image.trim() ? image.trim() : null,
        });
        route(run.overview);
      }
    } catch (e) {
      if (revision === planningRevision.current) setError(e.message);
    } finally {
      setPending("");
    }
  };

  return (
    <form class="card form" onSubmit={submit}>
      <div class="section-actions">
        <label htmlFor="harness-description">Conv 验证意图</label>
        <button class="btn tiny" type="button" disabled={!!pending} title="用模板替换当前验证意图"
          onClick={() => updateDescription(RESOLUTION_TEMPLATE)}>使用分辨率模板</button>
      </div>
      <textarea id="harness-description" rows={5} maxLength={12000} required disabled={!!pending}
        placeholder="写明输入尺寸、固定参数和需要覆盖的参数值。"
        value={description} onInput={(e) => updateDescription(e.target.value)} />
      <label>验证拓扑<select aria-label="验证拓扑" value={activation} disabled={!!pending}
        onChange={(e) => { setActivation(e.target.value); invalidatePlan(); }}>
        <option value="">Conv</option><option value="Relu">Conv → Relu</option>
      </select></label>
      <fieldset class="harness-scenario-options" aria-label="测试场景选项" disabled={!!pending}>
        <ScenarioPicker harness selected={scenarioIds} onSelect={(ids) => { setScenarioIds(ids); invalidatePlan(); }} />
      </fieldset>
      <fieldset class="harness-scenario-options" disabled={!!pending}>
        <legend>执行平台</legend>
        {platforms ? <div class="chips">{platforms.map((soc) => <label class="chip" key={soc}>
          <input type="checkbox" checked={targets.includes(soc)} onChange={(e) => {
            const checked = e.target.checked;
            setTargets((current) => checked ? platforms.filter((item) => item === soc || current.includes(item))
              : current.filter((item) => item !== soc));
            setImage("");
            invalidatePlan();
          }} />{soc}
        </label>)}</div> : platformError
          ? <button type="button" class="btn" onClick={() => { setPlatformError(false); setPlatformRequest((n) => n + 1); }}>重试加载执行平台</button>
          : <p class="dim" role="status">正在加载执行平台…</p>}
        {platforms && <p class="dim">{selectedGroup ? "各平台用自己的镜像执行同一份规格，预算按平台计算。"
          : !useAtc ? "当前只在本地运行 ONNX 与 GT。" : "可继续勾选其他平台进行对照。"}</p>}
      </fieldset>
      {singleTarget && <label>Docker 镜像<input type="text" value={image} maxLength={512} disabled={!!pending}
        placeholder="留空使用所选 SoC 的镜像档案"
        onInput={(e) => { setImage(e.target.value); invalidatePlan(); }} /></label>}
      {planInvalidated && pending !== "plan" && <p class="card msg warn" role="status">规划条件已变更，请重新生成规格。</p>}
      {!!plan?.clarifications?.length && <div role="status" class="coverage-report">
        <strong>待确认的问题</strong>
        <ul>{plan.clarifications.map((question) => <li key={question}>{question}</li>)}</ul>
        {included && <p class="dim">采用 {included}</p>}
        {excluded && <p class="dim">当前环境不符合 {excluded} 的适用条件</p>}
        <label>补充说明<textarea rows={3} maxLength={12000} value={answer} disabled={!!pending}
          onInput={(event) => setAnswer(event.target.value)} /></label>
      </div>}
      {plan?.sweep && <>
        <section class="task-panel" aria-label="待确认的规格">
          <h2>待确认的规格</h2>
          {plan.legal_cases != null && <p class="dim">合法组合 {plan.legal_cases} 个。本次最多执行 {
            Math.min(plan.legal_cases, Number(limit), rounds ? Number(rounds) * Number(batch) : Infinity)
          } 个。</p>}
          <dl class="harness-metrics">
            {Object.entries(AXES).map(([field, label]) => (
              <div key={field}><dt>{label}</dt><dd>{plan.sweep[field].map((value) =>
                Array.isArray(value) ? value.join(" × ") : value).join("、")}</dd></div>
            ))}
          </dl>
        </section>
        <fieldset class="harness-execution-options" aria-label="执行配置" disabled={!!pending}>
          {useAtc && <PrecisionFields values={precision || DEFAULT_PRECISION} onChange={setPrecision} />}
          <div class="row harness-budget">
            <div><label>轮数上限<input type="number" min="1" max="128" value={rounds}
              placeholder="不限轮数" onInput={(e) => setRounds(e.target.value)} /></label></div>
            <div><label>用例总上限<input type="number" required min="1" max="128" value={limit}
              onInput={(e) => setLimit(e.target.value)} /></label></div>
            <div><label>每轮用例数<input type="number" required min="1" max="16" value={batch}
              onInput={(e) => setBatch(e.target.value)} /></label></div>
          </div>
          <details>
            <summary>资源预算</summary>
            <div class="row harness-budget">
              <div><label>每轮超时（秒）<input type="number" min="60" max="3600" value={roundTime}
                onInput={(e) => setRoundTime(e.target.value)} /></label></div>
              <div><label>任务产物上限（MiB）<input type="number" min="128" max="102400" value={disk}
                placeholder="按轮检查，可留空" onInput={(e) => setDisk(e.target.value)} /></label></div>
            </div>
          </details>
          <label>产物保留<select value={retention} onChange={(e) => setRetention(e.target.value)}>
            <option value="all">保留全部产物</option>
            <option value="failures">仅保留失败用例的大体积产物</option>
          </select></label>
        </fieldset>
        <SubmissionReview image={plan.image} images={plan.images} included={included} excluded={excluded}
          selectedCount={scenarioIds.length} targets={targets} submitting={pending === "run"} />
      </>}
      {error && <div class="err" role="alert">{error}</div>}
      <button class="btn primary" type="submit" disabled={!platforms || !!pending || !description.trim() || (!!plan?.clarifications?.length && !answer.trim())}>
        {pending === "plan" ? "正在生成规格…" : pending === "run" ? "正在提交…" :
          plan?.sweep ? "确认规格并执行" : plan?.session_id ? "提交补充说明" : "生成待确认规格"}
      </button>
    </form>
  );
}
