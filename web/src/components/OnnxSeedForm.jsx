import { useRef, useState } from "preact/hooks";
import { Upload } from "lucide-preact";
import { Button } from "@/components/ui/button";

export function OnnxSeedForm({ seed, onSeed, uploading, onUploading, disabled }) {
  const input = useRef(null);
  const [error, setError] = useState("");

  const upload = async (event) => {
    const file = event.target.files[0];
    if (!file) return;
    onUploading(true);
    setError("");
    try {
      const params = new URLSearchParams({ name: file.name, include_graph: "true" });
      const result = await fetch("/api/uploads?" + params, {
        method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file,
      });
      const data = await result.json().catch(() => ({}));
      if (!result.ok || !data.seed_id || !data.structure) {
        throw new Error(typeof data.detail === "string" ? data.detail : "ONNX 上传或解析失败");
      }
      onSeed(data);
    } catch (e) {
      setError(e instanceof TypeError ? "无法连接服务，ONNX 未上传。请重试。" : e.message);
      if (input.current) input.current.value = "";
    } finally {
      onUploading(false);
    }
  };

  return <section class="task-panel">
    <div class="seed-upload">
      <div>
        <strong>ONNX 模型</strong>
        <p class="dim">可选 · 解析结构并加入任务 Prompt</p>
      </div>
      <input ref={input} type="file" accept=".onnx" aria-label="上传 ONNX" hidden
        disabled={uploading || disabled} onChange={upload} />
      <Button type="button" className="btn" variant="outline" size="sm"
        disabled={uploading || disabled} onClick={() => input.current?.click()}>
        <Upload aria-hidden="true" />{seed ? "更换模型" : "选择模型"}
      </Button>
    </div>
    {uploading && <p role="status">正在解析 ONNX…</p>}
    {seed && <>
      <div class="section-actions">
        <strong>{seed.name}</strong>
        <button type="button" class="btn tiny" disabled={disabled || uploading} onClick={() => {
          onSeed(null);
          if (input.current) input.current.value = "";
        }}>移除 ONNX</button>
      </div>
      <details>
        <summary>查看将追加的 ONNX 结构 JSON</summary>
        <pre class="term json-code select-text">{JSON.stringify(seed.structure, null, 2)}</pre>
      </details>
    </>}
    {error && <div role="alert" class="err">{error}</div>}
  </section>;
}
