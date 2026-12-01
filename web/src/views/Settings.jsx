import { useEffect, useState } from "preact/hooks";

const SECTIONS = [
  { key: "llm", title: "AI 端点", fields: [
    ["base_url", "Base URL"], ["model", "模型"], ["max_tokens", "最大长度", "number"],
    ["temperature", "温度", "number"], ["top_p", "top_p", "number"],
  ]},
  { key: "verify", title: "验证执行", fields: [
    ["do_convert", "模型转换", "check"], ["do_golden", "golden 推理", "check"],
    ["do_atc", "NPU 编译", "check"], ["do_funcsim", "指令仿真", "check"],
    ["do_analyze", "综合分析(默认开)", "check"], ["retry_budget", "失败重试次数", "number"],
  ]},
  { key: "npu", title: "NPU 工具链", fields: [
    ["image", "Docker 镜像"], ["soc", "目标 SoC"], ["compile_mode", "编译模式(wrapper/native)"],
    ["native_args", "原生模式透传参数"],
  ]},
  { key: "pools", title: "并发池", fields: [
    ["llm_concurrency", "LLM 并发", "number"], ["docker_concurrency", "Docker 并发", "number"],
  ]},
];

export function Settings() {
  const [cfg, setCfg] = useState(null);
  const [dirty, setDirty] = useState(false);
  const [msg, setMsg] = useState("");

  useEffect(() => { fetch("/api/settings").then((r) => r.json()).then(setCfg); }, []);

  if (!cfg) return <div class="empty">加载中…</div>;

  const set = (sec, k, v) => { setDirty(true); setCfg({ ...cfg, [sec]: { ...cfg[sec], [k]: v } }); };

  const save = async () => {
    const body = JSON.parse(JSON.stringify(cfg));
    const r = await fetch("/api/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (r.ok) { setCfg(await r.json()); setDirty(false); setMsg("已保存"); }
    else setMsg(await r.text());
  };

  const testLLM = async () => {
    setMsg("测试中…");
    const r = await fetch("/api/settings/test-llm", { method: "POST" });
    const d = await r.json();
    setMsg(d.ok ? `连接正常，模型：${(d.models || []).slice(0, 5).join(", ")}` : `失败：${d.error}`);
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
