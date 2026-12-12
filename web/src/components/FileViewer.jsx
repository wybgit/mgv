import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { X, Download, Box } from "lucide-preact";
import { GraphPane } from "./GraphPane.jsx";

/** 产物查看抽屉：json/npy/bin/txt 富预览，onnx 内嵌 netron，其余下载。 */
export function FileViewer({ jobId, file, onClose }) {
  const drawer = useRef(null);
  useLayoutEffect(() => { drawer.current.showModal(); }, []);

  const name = file.path.split("/").pop();
  const src = `/api/jobs/${jobId}/files?path=${encodeURIComponent(file.path)}`;
  const model = /\.onnx$/i.test(name);

  return (
    <dialog class={"fv" + (model ? " fv-model" : "")} ref={drawer} aria-labelledby="file-viewer-title" onClose={onClose}
      onClick={(e) => { if (e.target === e.currentTarget) drawer.current.close(); }}>
      <header class="fv-head">
        <Box size={16} />
        <b class="mono fv-title" id="file-viewer-title" title={file.path}>{name}</b>
        <span class="dim fv-size">{fmtSize(file.size)}</span>
        <a class="btn tiny" href={`${src}&mode=download`} download><Download size={13} /> 下载</a>
        <button type="button" class="icon-btn" onClick={() => drawer.current.close()} title="关闭 (Esc)"><X size={16} /></button>
      </header>
      <div class="fv-body">
        <FilePreview jobId={jobId} file={file} onDismiss={() => drawer.current.close()} />
      </div>
    </dialog>
  );
}

export function FilePreview({ jobId, file, onDismiss }) {
  const name = file.path.split("/").pop();
  const ext = name.slice(name.lastIndexOf(".")).toLowerCase();
  const src = "/api/jobs/" + jobId + "/files?path=" + encodeURIComponent(file.path);
  if (ext === ".onnx") return <NetronView src={src} name={name} onDismiss={onDismiss} />;
  if (ext === ".npy") return <NpyView src={src} />;
  if (ext === ".json") return <JsonView src={src} />;
  if (ext === ".bin") return <BinView src={src} />;
  if (ext === ".dot") return <DotView jobId={jobId} file={file} />;
  if (ext === ".om") return <div class="empty">om 模型为 NPU 专用格式，请下载后用 ATC 工具链查看</div>;
  if ([".txt", ".log", ".md", ".csv", ".cfg", ".ini", ".py"].includes(ext)) {
    return file.live ? <LiveLog src={src + "&mode=tail"} /> : <TxtView src={src} />;
  }
  return <div class="empty">此文件可下载后查看。</div>;
}

function LiveLog({ src }) {
  const [text, setText] = useState("");
  const [error, setError] = useState(false);
  useEffect(() => {
    const request = new AbortController();
    let timer;
    async function refresh() {
      try {
        const response = await fetch(src, { signal: request.signal });
        if (!response.ok) throw new Error();
        const content = await response.text();
        if (!request.signal.aborted) {
          setText(content);
          setError(false);
        }
      } catch {
        if (!request.signal.aborted) setError(true);
      } finally {
        if (!request.signal.aborted) timer = setTimeout(refresh, 1500);
      }
    }
    void refresh();
    return () => { request.abort(); clearTimeout(timer); };
  }, [src]);
  return <><p class="dim">{error ? "读取中断，正在重试" : "正在追加 · 最近 64 KB"}</p>
    <pre class="term txt-view">{cleanLog(text)}</pre></>;
}

function fmtSize(n) {
  if (n == null) return "";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

function usePreview(src, mode = "json") {
  const [request, setRequest] = useState(0);
  const [result, setResult] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    fetch(src, { signal: controller.signal })
      .then(async (response) => {
        if (response.status === 404) throw new Error("文件不存在或已清理（HTTP 404）");
        if (!response.ok) throw new Error("HTTP " + response.status);
        if (response.headers.get("content-type")?.includes("text/html")) throw new Error("响应格式不正确");
        const data = mode === "text" ? await response.text() : await response.json();
        if (!controller.signal.aborted) setResult({ src, request, data });
      })
      .catch((cause) => { if (!controller.signal.aborted) setResult({ src, request, error: cause.message }); });
    return () => controller.abort();
  }, [src, mode, request]);

  const current = result?.src === src && result?.request === request ? result : null;
  return { ...current, loading: current === null, retry: () => setRequest((n) => n + 1) };
}

function PreviewError({ error, retry }) {
  return <div class="section-actions">
    <span class="err" role="alert">文件预览加载失败（{error}）</span>
    <button type="button" class="btn tiny" onClick={retry}>重试预览</button>
  </div>;
}

/** ONNX → netron 内嵌（本地 /netron 静态前端，?url= 加载模型字节）。 */
function NetronView({ src, name, onDismiss }) {
  const frame = useRef(null);
  const url = `/netron/index.html?url=${encodeURIComponent(src)}&identifier=${encodeURIComponent(name)}`;
  useEffect(() => {
    if (!onDismiss) return;
    const element = frame.current;
    let target;
    const dismiss = (event) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      onDismiss();
    };
    const bind = () => {
      target?.removeEventListener("keydown", dismiss, true);
      target = element.contentDocument;
      target?.addEventListener("keydown", dismiss, true);
    };
    element.addEventListener("load", bind);
    bind();
    return () => {
      element.removeEventListener("load", bind);
      target?.removeEventListener("keydown", dismiss, true);
    };
  }, [url, onDismiss]);
  return (
    <div class="onnx-view">
      <iframe ref={frame} src={url} class="netron-frame" title="ONNX 模型查看器" />
      <a class="btn tiny onnx-open" href={url} target="_blank" rel="noreferrer">在新窗口查看</a>
    </div>
  );
}

function NpyView({ src }) {
  const { data, error, loading, retry } = usePreview(src);
  if (error) return <PreviewError error={error} retry={retry} />;
  if (loading) return <Loading />;
  return (
    <div class="npy-view">
      <div class="metrics">
        <div class="big"><b>{data.shape?.join("×") || "-"}</b><span>shape</span></div>
        <div class="big"><b>{data.dtype}</b><span>dtype</span></div>
        <div class="big"><b>{fmtNum(data.min)}</b><span>min</span></div>
        <div class="big"><b>{fmtNum(data.max)}</b><span>max</span></div>
        <div class="big"><b>{fmtNum(data.mean)}</b><span>mean</span></div>
      </div>
      <b class="dim">前 16 个值</b>
      <pre class="term npy-vals">{data.head16?.map((v, i) => (
        <span key={i} class="tl info">{fmtNum(v)}  </span>
      ))}</pre>
    </div>
  );
}

function JsonView({ src }) {
  const { data, error, loading, retry } = usePreview(src);
  const [folded, setFolded] = useState(false);
  const [copyStatus, setCopyStatus] = useState("");
  if (error) return <PreviewError error={error} retry={retry} />;
  if (loading) return <Loading />;
  const payload = data?.kind === "json" ? data.data : data;
  const copy = async () => {
    setCopyStatus("busy");
    try {
      if (!navigator.clipboard) throw new Error("剪贴板不可用");
      await navigator.clipboard.writeText(JSON.stringify(payload, null, 2));
      setCopyStatus("copied");
    } catch {
      setCopyStatus("failed");
    }
  };
  return (
    <div class="json-view">
      <div class="json-toolbar">
        <button type="button" class="btn tiny" onClick={() => setFolded(!folded)}>{folded ? "展开全部" : "折叠"}</button>
        <button type="button" class="btn tiny" onClick={copy} disabled={copyStatus === "busy"}>
          {copyStatus === "busy" ? "复制中…" : "复制"}
        </button>
      </div>
      {copyStatus === "copied" && <div class="dim" role="status">已复制 JSON</div>}
      {copyStatus === "failed" && <div class="err" role="alert">复制失败，请选中文本手动复制。</div>}
      <pre class="term json-code" dangerouslySetInnerHTML={{ __html: jsonHighlight(payload, folded) }} />
    </div>
  );
}

function BinView({ src }) {
  const { data, error, loading, retry } = usePreview(src);
  if (error) return <PreviewError error={error} retry={retry} />;
  if (loading) return <Loading />;
  return (
    <div class="npy-view">
      <div class="metrics">
        <div class="big"><b>{fmtSize(data.size)}</b><span>文件大小</span></div>
        <div class="big"><b>{data.kind === "bin-f32" ? "float32" : "?"}</b><span>假定类型</span></div>
        <div class="big"><b>{Math.floor(data.size / 4)}</b><span>元素数</span></div>
      </div>
      {data.head && (
        <>
          <b class="dim">前 {data.head.length} 个 float32 值</b>
          <pre class="term npy-vals">{data.head.map((v, i) => (
            <span key={i} class="tl info">{fmtNum(v)}  </span>
          ))}</pre>
        </>
      )}
    </div>
  );
}

function TxtView({ src }) {
  const { data, error, loading, retry } = usePreview(src, "text");
  if (error) return <PreviewError error={error} retry={retry} />;
  if (loading) return <Loading />;
  return <pre class="term txt-view">{cleanLog(data)}</pre>;
}

/** ATC 中间图的图像和 DOT 源码可以分别重试。 */
function DotView({ jobId, file }) {
  const path = encodeURIComponent(file.path);
  return (
    <GraphPane title={file.path.split("/").pop()}
      svgUrl={"/api/jobs/" + jobId + "/render-dot?path=" + path}
      dotUrl={"/api/jobs/" + jobId + "/files?path=" + path} />
  );
}

const ANSI_RE = /\[[0-9;]*m/g;
export function cleanLog(text) {
  return text.replace(ANSI_RE, "").replace(/\r\n?/g, "\n");
}

function Loading() {
  return <div class="empty" role="status">正在加载文件预览…</div>;
}

function fmtNum(v) {
  if (v == null || Number.isNaN(v)) return String(v);
  if (Number.isInteger(v)) return String(v);
  return Math.abs(v) >= 1e-4 ? v.toFixed(6) : v.toExponential(3);
}

/** 轻量 JSON 语法高亮（无外部依赖）。depth 截断折叠。 */
function jsonHighlight(obj, folded) {
  const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const MAX_DEPTH = folded ? 2 : 8;
  const walk = (v, depth) => {
    if (depth > MAX_DEPTH) return `<span class="j-plain">…</span>`;
    if (v === null) return `<span class="j-null">null</span>`;
    if (typeof v === "number") return `<span class="j-num">${v}</span>`;
    if (typeof v === "boolean") return `<span class="j-bool">${v}</span>`;
    if (typeof v === "string") return `<span class="j-str">"${esc(v.length > 300 ? v.slice(0, 300) + "…" : v)}"</span>`;
    if (Array.isArray(v)) {
      if (!v.length) return `[]`;
      const items = v.slice(0, 50).map((x) => walk(x, depth + 1));
      if (v.length > 50) items.push(`<span class="j-plain">… ${v.length - 50} more</span>`);
      return `[${items.join(",\n")}]`;
    }
    const keys = Object.keys(v);
    if (!keys.length) return `{}`;
    const items = keys.slice(0, 30).map((k) =>
      `<span class="j-key">"${esc(k)}"</span>: ${walk(v[k], depth + 1)}`);
    if (keys.length > 30) items.push(`<span class="j-plain">… ${keys.length - 30} more keys</span>`);
    return `{${items.join(",\n")}}`;
  };
  return walk(obj, 0);
}
