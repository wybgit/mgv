import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { PrecisionFields, precisionPayload } from "../components/PrecisionFields.jsx";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";

const SECTIONS = [
  { key: "llm", title: "AI 端点", fields: [
    ["base_url", "Base URL"], ["model", "模型"], ["max_tokens", "最大长度", "number"],
    ["temperature", "温度", "number"], ["top_p", "top_p", "number"],
  ]},
  { key: "verify", title: "验证执行", fields: [
    ["do_convert", "生成 ONNX", "check"], ["do_golden", "golden 推理", "check"],
    ["do_atc", "模型转换", "check"], ["do_funcsim", "指令仿真", "check"],
    ["do_analyze", "执行结束后自动 AI 归因", "check"], ["retry_budget", "每个用例的自动修复次数", "number"],
    ["force_discussion", "全自动任务强制开启讨论", "check"],
  ]},
  { key: "pools", title: "并发池", fields: [
    ["llm_concurrency", "LLM 并发", "number"], ["docker_concurrency", "Docker 并发", "number"],
  ]},
];


async function readJson(response, failure) {
  const data = await response.json().catch(() => null);
  if (!response.ok || data == null) {
    throw new Error(typeof data?.detail === "string" ? data.detail : failure);
  }
  return data;
}

function requestError(error, fallback) {
  return error instanceof TypeError ? fallback : error.message;
}

function PlatformProfiles({ profiles, onUpdate }) {
  const [capabilities, setCapabilities] = useState({ recipes: {}, records: [] });
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [pending, setPending] = useState(null);
  const [openTarget, setOpenTarget] = useState("");
  const [error, setError] = useState({});
  const [selection, setSelection] = useState({});
  const [force, setForce] = useState({});
  const refreshId = useRef(0);
  const refresh = async (signal) => {
    const id = ++refreshId.current;
    const isCurrent = () => !signal?.aborted && refreshId.current === id;
    setLoading(true);
    setLoadError("");
    try {
      const response = await fetch("/api/harness/capabilities", { signal });
      const data = await readJson(response, "无法加载能力矩阵");
      if (!data.recipes || !Array.isArray(data.records)) throw new Error("能力矩阵响应无效");
      if (isCurrent()) setCapabilities(data);
    } catch (e) {
      if (isCurrent()) setLoadError(requestError(e, "无法加载能力矩阵"));
    } finally {
      if (isCurrent()) setLoading(false);
    }
  };

  useEffect(() => {
    const controller = new AbortController();
    void refresh(controller.signal);
    return () => controller.abort();
  }, []);

  const measure = async (target, image, recipes, single = false) => {
    if (pending) return;
    setPending({ target, single });
    setError((current) => ({ ...current, [target]: "" }));
    try {
      const response = await fetch(single ? "/api/harness/probes" : "/api/harness/capabilities", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(single ? { target, image, recipe: recipes[0] }
          : { target, image, recipes, refresh: !!force[target] }),
      });
      await readJson(response, "检查失败");
      await refresh();
    } catch (e) {
      setError((current) => ({ ...current, [target]: requestError(e, "探测请求失败，请重试") }));
    } finally {
      setPending(null);
    }
  };

  const openImage = profiles?.[openTarget]?.image || "";
  const openRecords = capabilities.records.filter((row) => row.requested_soc === openTarget);
  const openSelection = selection[openTarget] ?? Object.keys(capabilities.recipes);
  return <>
    {loadError && !openTarget && <MatrixLoadError message={loadError} onRetry={() => refresh()} />}
    {Object.keys(profiles || {}).map((target) => {
      const profile = profiles?.[target] || {};
      const defaults = profile.precision?.default || {};
      const values = { cosine_min: String(defaults.cosine_min ?? 0.95),
        atol: String(defaults.atol ?? ""), rtol: String(defaults.rtol ?? "") };
      const targetRecords = capabilities.records.filter((row) => row.requested_soc === target);
      const latest = targetRecords.find((row) => row.image === profile.image?.trim() && row.recipe === "conv");
      return <section class="card task-panel" key={target}>
        <h3>{target} 验证档案</h3>
        <label class="settings-image-field">{target} 镜像<Input type="text" value={profile.image || ""}
          onInput={(e) => onUpdate(target, "image", e.target.value)} /></label>
        <PrecisionFields values={values} onChange={(fields) => onUpdate(target, "precision", {
          ...profile.precision, default: fields,
        })} />
        <div class="platform-actions">
          <button type="button" class="btn" disabled={!!pending || !profile.image?.trim()}
            onClick={() => measure(target, profile.image, ["conv"], true)}>
            {pending?.target === target && pending.single ? "正在运行探针…" : "运行 " + target + " 探针"}
          </button>
          <button type="button" class="btn" aria-haspopup="dialog"
            onClick={() => setOpenTarget(target)}>查看能力矩阵</button>
        </div>
        {latest && <p class="dim platform-status">{latest.ok ? "该标签最近探测通过 · 实际 " + latest.observed_soc
          : "该标签最近探测失败 · " + latest.error}</p>}
        {error[target] && openTarget !== target && <div class="err" role="alert">{error[target]}</div>}
      </section>;
    })}
    {openTarget && <CapabilityDialog key={openTarget} target={openTarget} image={openImage}
      recipes={capabilities.recipes} records={openRecords} selected={openSelection}
      force={!!force[openTarget]} pending={pending} error={error[openTarget]}
      loading={loading} loadError={loadError} onRetry={() => refresh()}
      onToggle={(key, checked) => setSelection((current) => ({ ...current,
        [openTarget]: checked ? [...openSelection, key] : openSelection.filter((item) => item !== key),
      }))}
      onForce={(checked) => setForce((current) => ({ ...current, [openTarget]: checked }))}
      onRun={() => measure(openTarget, openImage, openSelection)}
      onClose={() => setOpenTarget("")} />}
  </>;
}

function MatrixLoadError({ message, onRetry }) {
  return <div class="section-actions">
    <span class="err" role="alert">{message}</span>
    <button type="button" class="btn" onClick={onRetry}>重新加载能力矩阵</button>
  </div>;
}

function CapabilityDialog({ target, image, recipes, records, selected, force, pending, error,
                            loading, loadError, onRetry, onToggle, onForce, onRun, onClose }) {
  const ref = useRef(null);
  useLayoutEffect(() => { ref.current.showModal(); }, []);

  return <dialog ref={ref} class="capability-dialog" aria-labelledby="capability-title" onClose={onClose}>
    <header class="capability-header">
      <h2 id="capability-title">{target} 能力矩阵</h2>
      <button type="button" class="btn" aria-label="关闭能力矩阵" onClick={() => ref.current.close()}>关闭</button>
    </header>
    <div class="capability-body">
      {image && <p class="capability-image">当前镜像 <code>{image}</code></p>}
      {loading && <p class="dim" role="status">正在加载能力矩阵…</p>}
      {loadError && <MatrixLoadError message={loadError} onRetry={onRetry} />}
      <fieldset class="capability-fieldset">
        <legend>测试项</legend>
        <div class="capability-options">
          {Object.entries(recipes).map(([key, label]) => <label key={key}>
            <input type="checkbox" checked={selected.includes(key)} disabled={!!pending}
              onChange={(e) => onToggle(key, e.target.checked)} />
            {label}
          </label>)}
          {!Object.keys(recipes).length && !loading && !loadError && <span class="dim">暂无测试项</span>}
        </div>
        <div class="capability-run">
          <label>
            <input type="checkbox" checked={force} disabled={!!pending} onChange={(e) => onForce(e.target.checked)} />
            重新探测，忽略已通过的记录
          </label>
          <button type="button" class="btn primary" disabled={!!pending || loading || !image.trim() || !selected.length}
            onClick={onRun}>{pending?.target === target && !pending.single ? "正在运行测试…" : "运行所选测试"}</button>
        </div>
      </fieldset>
      {error && <div class="err" role="alert">{error}</div>}
      <div>
        <h3>探测结果</h3>
        <p class="dim">每条结果对应一个固定模型和一次解析到的镜像 ID。更换标签指向后可重新探测。</p>
      </div>
      {(records.length > 0 || (!loading && !loadError)) && <CapabilityTable records={records} />}
    </div>
  </dialog>;
}

function ProbeDetails({ fixture, precision }) {
  const formatTensors = (tensors = []) => tensors.map(({ name, shape, dtype }) =>
    name + " " + shape.join("×") + (dtype ? " " + dtype : "")).join("、");
  return <details class="capability-evidence">
    <summary>探测详情</summary>
    {fixture?.inputs && <div>输入 {formatTensors(fixture.inputs)}</div>}
    {fixture?.outputs && <div>参考输出 {formatTensors(fixture.outputs)}</div>}
    {fixture?.nodes?.map((node) => <div key={node.name}>
      <b>{node.op_type}</b>
      {Object.entries(node.attributes || {}).map(([name, value]) => <code key={name}>
        {" "}{name}={JSON.stringify(value)}
      </code>)}
    </div>)}
    {Object.entries(precision?.outputs || {}).map(([name, value]) => <div key={name}>
      {name} · {value.pass ? "通过" : "失败"}
      {typeof value.cosine === "number" && " · 余弦 " + value.cosine.toFixed(6)}
      {typeof value.max_abs === "number" && " · 最大绝对误差 " + value.max_abs.toPrecision(4)}
      {" · "}{value.shape_matches == null ? "仿真维度未核验" : value.shape_matches ? "仿真维度一致" : "仿真维度不一致"}
    </div>)}
    {fixture?.model_sha256 && <div>模型 SHA-256 <code>{fixture.model_sha256}</code></div>}
  </details>;
}

function CapabilityTable({ records }) {
  if (!records.length) return <p class="dim">暂无探测结果</p>;
  return <div class="capability-table-wrap">
    <table class="jobs-table capability-table">
      <thead><tr><th scope="col">测试项</th><th scope="col">结果与证据</th></tr></thead>
      <tbody>{records.map((item) => <tr key={item.recipe + ":" + (item.image_id || item.image)}>
        <td>{item.capability}
          {item.fixture && <div class="dim">{item.fixture.inputs.map((input) =>
            input.name + " " + input.shape.join("×")).join("、")}</div>}
        </td>
        <td>
          <b class={item.ok ? "ok-i" : "fail-i"}>{item.ok ? "通过" : "失败"}</b>
          {item.observed_soc && <div>实际目标 {item.observed_soc}</div>}
          {item.atc_toolkits?.length > 0 && <div>ATC {item.atc_toolkits.join("、")}</div>}
          {item.mindcmd_version && <div>MindCmd {item.mindcmd_version}</div>}
          {item.precision?.outputs && <div>{Object.keys(item.precision.outputs).length} 个比对输出</div>}
          {item.error && <div class="dim">{item.error}</div>}
          {(item.fixture || item.precision?.outputs) && <ProbeDetails fixture={item.fixture} precision={item.precision} />}
          <div class="dim" title={item.image_id}>{item.image} {item.image_id?.slice(0, 19)}</div>
          <small class="dim">{item.tested_at && new Date(item.tested_at).toLocaleString()}</small>
        </td>
      </tr>)}</tbody>
    </table>
  </div>;
}

export function Settings() {
  const [cfg, setCfg] = useState(null);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [loadError, setLoadError] = useState("");
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testingLLM, setTestingLLM] = useState(false);
  const [apiKeyDraft, setApiKeyDraft] = useState("");
  const revision = useRef(0);
  const [docker, setDocker] = useState(null);
  const [probing, setProbing] = useState(false);
  const [msg, setMsg] = useState(null);
  const [gitProbe, setGitProbe] = useState(null);
  const [checkingGit, setCheckingGit] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setLoadError("");
    async function load() {
      try {
        const response = await fetch("/api/settings", { signal });
        const settings = await readJson(response, "无法加载设置");
        if (!settings.npu || !settings.llm || !settings.verify || !settings.pools) {
          throw new Error("设置响应无效");
        }
        if (!signal.aborted) setCfg(settings);
      } catch (e) {
        if (!signal.aborted) setLoadError(requestError(e, "无法加载设置，请检查连接后重试"));
      }
    }
    void load();
    return () => controller.abort();
  }, [loadAttempt]);

  if (!cfg) return <section>
    <header class="page-head"><h1>设置</h1></header>
    {loadError
      ? <div class="empty">
          <p class="err" role="alert">{loadError}</p>
          <button type="button" class="btn" onClick={() => {
            setLoadError("");
            setLoadAttempt((attempt) => attempt + 1);
          }}>重新加载设置</button>
        </div>
      : <div class="empty" role="status">正在加载设置…</div>}
  </section>;

  const markDirty = () => {
    revision.current += 1;
    setDirty(true);
  };

  const set = (sec, k, v) => {
    markDirty();
    setCfg((current) => ({ ...current, [sec]: { ...current[sec], [k]: v } }));
  };

  const save = async () => {
    if (!dirty || saving || testingLLM) return;
    const submittedRevision = revision.current;
    const submittedKey = apiKeyDraft.trim();
    const body = JSON.parse(JSON.stringify(cfg));
    delete body.llm.api_key;
    if (submittedKey) body.llm.api_key = submittedKey;
    setSaving(true);
    setMsg(null);
    try {
      for (const profile of Object.values(body.npu.profiles || {})) {
        const defaults = profile.precision?.default;
        if (defaults) profile.precision = { ...profile.precision, ...precisionPayload({
          cosine_min: String(defaults.cosine_min ?? ""), atol: String(defaults.atol ?? ""),
          rtol: String(defaults.rtol ?? ""),
        }) };
      }
      const response = await fetch("/api/settings", {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      const saved = await readJson(response, "设置保存失败");
      if (revision.current === submittedRevision) {
        setCfg(saved);
        setDirty(false);
        setApiKeyDraft("");
        setMsg({ text: "已保存" });
      } else {
        setCfg((current) => ({ ...current, llm: { ...current.llm, api_key: saved.llm.api_key } }));
        if (submittedKey) setApiKeyDraft((current) => current.trim() === submittedKey ? "" : current);
        setMsg({ text: "已保存提交时的设置，仍有未保存修改" });
      }
    } catch (e) {
      setMsg({ text: requestError(e, "设置保存失败，请检查连接后重试"), error: true });
    } finally {
      setSaving(false);
    }
  };

  const testGit = async () => {
    setCheckingGit(true);
    setGitProbe(null);
    try {
      const response = await fetch("/api/git-cases/test", { method: "POST" });
      const result = await readJson(response, "Git 仓库连接失败");
      setGitProbe({ text: result.branch_exists ? "已连接，可读取 " + result.branch + " 分支"
        : "已连接，首次上传将创建 " + result.branch + " 分支" });
    } catch (e) {
      setGitProbe({ error: true, text: requestError(e, "Git 仓库连接失败") });
    } finally {
      setCheckingGit(false);
    }
  };
  const git = cfg.git_cases || {};
  const updateGit = (key, value) => {
    setGitProbe(null);
    set("git_cases", key, value);
  };

  const testLLM = async () => {
    if (testingLLM || saving) return;
    setTestingLLM(true);
    setMsg(null);
    try {
      const response = await fetch("/api/settings/test-llm", { method: "POST" });
      const result = await readJson(response, "LLM 连接测试失败");
      if (!result.ok) throw new Error(result.error || "LLM 连接测试失败");
      const models = (result.models || []).slice(0, 5);
      setMsg({ text: models.length ? "连接正常，模型：" + models.join(", ") : "LLM 连接正常" });
    } catch (e) {
      setMsg({ text: requestError(e, "LLM 连接测试请求失败，请重试"), error: true });
    } finally {
      setTestingLLM(false);
    }
  };

  const testDocker = async () => {
    if (probing) return;
    const image = cfg.npu.image;
    setProbing(true);
    setDocker(null);
    try {
      const response = await fetch("/api/settings/test-docker", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ image }),
      });
      const result = await readJson(response, "Docker 检查请求失败");
      setDocker({ ...result, requested: image });
    } catch (e) {
      setDocker({ requested: image, error: requestError(e, "Docker 检查请求失败，请重试") });
    } finally {
      setProbing(false);
    }
  };

  const apiKeyInput = (sec) => {
    if (sec.key !== "llm") return null;
    return (
      <label>
        API Key{cfg.llm.api_key && <span class="dim">（已配置）</span>}
        <input type="password" placeholder="留空保持不变" value={apiKeyDraft}
          onInput={(e) => { markDirty(); setApiKeyDraft(e.target.value); }} />
      </label>
    );
  };

  return (
    <section>
      <header class="page-head">
        <h1>设置</h1>
        <div class="head-actions">
          <button type="button" class="btn" disabled={testingLLM || saving} onClick={testLLM}
            title="使用已保存的 LLM 设置">{testingLLM ? "测试连接中…" : "测试 LLM 连接"}</button>
          <Button type="button" className="btn primary" disabled={!dirty || saving || testingLLM} onClick={save}>
            {saving ? "保存中…" : "保存"}
          </Button>
        </div>
      </header>
      {msg && <div class={"card msg" + (msg.error ? " err" : "")} role={msg.error ? "alert" : "status"}>{msg.text}</div>}
      {dirty && <div class="card msg warn">有未保存修改</div>}
      <div class="settings-grid">
        <Card as="section" className="card task-panel settings-panel">
          <h3>用例 Git 仓库</h3>
          <label class="settings-endpoint-field">Git 仓库地址
            <Input value={git.url || ""} onInput={(e) => updateGit("url", e.target.value)}
              placeholder="https://github.com/wybgit/ai-test-testcases.git" />
          </label>
          <label>Git 分支<Input value={git.branch ?? "main"} onInput={(e) => updateGit("branch", e.target.value)} /></label>
          <label>用例工程目录<Input value={git.project ?? "mgv"} onInput={(e) => updateGit("project", e.target.value)} /></label>
          <p class="dim">上传目录为 projects/{git.project || "mgv"}/任务 ID。服务端 Git 凭据用于读取和推送，写权限在上传时确认。</p>
          <button type="button" class="btn" disabled={dirty || saving || checkingGit || !git.url}
            onClick={testGit}>{checkingGit ? "连接检查中…" : "检查 Git 连接"}</button>
          {gitProbe && <p class={gitProbe.error ? "err" : "dim"} role={gitProbe.error ? "alert" : "status"}>{gitProbe.text}</p>}
        </Card>
        <Card as="section" className="card task-panel settings-panel">
          <h3>Docker 模型验证后端</h3>
          <label class="settings-image-field">验证镜像
            <Input type="text" value={cfg.npu.image} onInput={(e) => set("npu", "image", e.target.value)}
              placeholder="仓库/镜像:标签" />
          </label>
          <p class="dim">镜像需提供 MindCmd oneclick 工具链。保存后，新任务使用所选镜像。</p>
          <button type="button" class="btn" onClick={testDocker} disabled={probing || !cfg.npu.image.trim()}>
            {probing ? "检查中…" : "检查 Docker 与镜像"}
          </button>
          {docker?.requested === cfg.npu.image && <div role={docker.ok ? "status" : "alert"} class={docker.ok ? "dim" : "err"}>
            {docker.ok ? "Docker " + docker.version + " 可用，已找到镜像 " + docker.image_id
              : (docker.docker_ok ? "Docker 已连接 · " : "") + (docker.error || "检查失败")}
          </div>}
        </Card>
        <PlatformProfiles profiles={cfg.npu.profiles} onUpdate={(target, key, value) =>
          set("npu", "profiles", { ...cfg.npu.profiles, [target]: { ...cfg.npu.profiles[target], [key]: value } })} />
        {SECTIONS.map((sec) => (
          <Card className="card settings-panel" key={sec.key}>
            <h3>{sec.title}</h3>
            {sec.fields.map(([k, label, kind]) => (
              <label key={k} class={k === "base_url" ? "settings-endpoint-field" : undefined}>
                {label}
                {kind === "check"
                  ? <input type="checkbox" checked={!!cfg[sec.key][k]} onChange={(e) => set(sec.key, k, e.target.checked)} />
                  : <input type={kind === "number" ? "number" : "text"} value={cfg[sec.key][k]}
                      step="any" onChange={(e) => set(sec.key, k, kind === "number" ? +e.target.value : e.target.value)} />}
              </label>
            ))}
            {sec.key === "verify" && <p class="dim">开启后，新提交的全自动任务即使判为简单，也会进行 A/B 审核，仍遵守任务的讨论轮数上限。</p>}
            {apiKeyInput(sec)}
          </Card>
        ))}
      </div>
    </section>
  );
}
