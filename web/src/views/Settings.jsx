import { useEffect, useState } from "preact/hooks";

const SECTIONS = [
  { key: "llm", title: "AI 端点", fields: [
    ["base_url", "Base URL"], ["model", "模型"], ["max_tokens", "最大长度", "number"],
    ["temperature", "温度", "number"], ["top_p", "top_p", "number"],
  ]},
  { key: "verify", title: "验证执行", fields: [
    ["do_convert", "模型转换", "check"], ["do_golden", "golden 推理", "check"],
    ["do_atc", "NPU 编译", "check"], ["do_funcsim", "指令仿真", "check"],
    ["do_analyze", "执行结束后自动 AI 归因", "check"], ["retry_budget", "每个用例的自动修复次数", "number"],
  ]},
  { key: "pools", title: "并发池", fields: [
    ["llm_concurrency", "LLM 并发", "number"], ["docker_concurrency", "Docker 并发", "number"],
  ]},
];

export function Settings() {
  const [cfg, setCfg] = useState(null);
  const [dirty, setDirty] = useState(false);
  const [docker, setDocker] = useState(null);
  const [probing, setProbing] = useState(false);
  const [msg, setMsg] = useState("");

  useEffect(() => { fetch("/api/settings").then((r) => r.json()).then(setCfg); }, []);

  if (!cfg) return <div class="empty">加载中…</div>;

  const set = (sec, k, v) => { setDirty(true); setCfg({ ...cfg, [sec]: { ...cfg[sec], [k]: v } }); };

  const save = async () => {
    const body = JSON.parse(JSON.stringify(cfg));
    const r = await fetch("/api/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (r.ok) { setCfg(await r.json()); setDirty(false); setMsg("已保存"); }
    else {
      const result = await r.json().catch(() => ({}));
      setMsg(typeof result.detail === "string" ? result.detail : "设置保存失败");
    }
  };

  const testLLM = async () => {
    setMsg("测试中…");
    const r = await fetch("/api/settings/test-llm", { method: "POST" });
    const d = await r.json();
    setMsg(d.ok ? `连接正常，模型：${(d.models || []).slice(0, 5).join(", ")}` : `失败：${d.error}`);
  };

  const testDocker = async () => {
    const image = cfg.npu.image;
    setProbing(true);
    setDocker(null);
    try {
      const r = await fetch("/api/settings/test-docker", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ image }),
      });
      const result = await r.json();
      setDocker({ ...result, requested: image, error: result.error || result.detail });
    } catch {
      setDocker({ requested: image, error: "Docker 检查请求失败" });
    } finally {
      setProbing(false);
    }
  };

  const apiKeyInput = (sec) => {
    if (sec.key !== "llm") return null;
    return (
      <label>
        API Key{typeof cfg.llm.api_key === "boolean" && <span class="dim">（已配置）</span>}
        <input type="password" placeholder="留空保持不变"
          onChange={(e) => { if (e.target.value) set("llm", "api_key", e.target.value); }} />
      </label>
    );
  };

  return (
    <section>
      <header class="page-head">
        <h1>设置</h1>
        <div class="head-actions">
          <button class="btn" onClick={testLLM}>测试 LLM 连接</button>
          <button class="btn primary" disabled={!dirty} onClick={save}>保存</button>
        </div>
      </header>
      {msg && <div class="card msg">{msg}</div>}
      {dirty && <div class="card msg warn">有未保存修改</div>}
      <div class="settings-grid">
        <section class="card task-panel">
          <h3>Docker 模型验证后端</h3>
          <label>验证镜像
            <input value={cfg.npu.image} onInput={(e) => set("npu", "image", e.target.value)}
              placeholder="仓库/镜像:标签" />
          </label>
          <p class="dim">镜像需提供 MindCmd oneclick 工具链。保存后，新任务使用所选镜像。</p>
          <button type="button" class="btn" onClick={testDocker} disabled={probing || !cfg.npu.image.trim()}>
            {probing ? "检查中…" : "检查 Docker 与镜像"}
          </button>
          {docker?.requested === cfg.npu.image && <div role="status" class={docker.ok ? "dim" : "err"}>
            {docker.ok ? "Docker " + docker.version + " 可用，已找到镜像 " + docker.image_id
              : (docker.docker_ok ? "Docker 已连接 · " : "") + (docker.error || "检查失败")}
          </div>}
        </section>
        {SECTIONS.map((sec) => (
          <div class="card" key={sec.key}>
            <h3>{sec.title}</h3>
            {sec.fields.map(([k, label, kind]) => (
              <label key={k}>
                {label}
                {kind === "check"
                  ? <input type="checkbox" checked={!!cfg[sec.key][k]} onChange={(e) => set(sec.key, k, e.target.checked)} />
                  : <input type={kind === "number" ? "number" : "text"} value={cfg[sec.key][k]}
                      step="any" onChange={(e) => set(sec.key, k, kind === "number" ? +e.target.value : e.target.value)} />}
              </label>
            ))}
            {apiKeyInput(sec)}
          </div>
        ))}
      </div>
    </section>
  );
}
