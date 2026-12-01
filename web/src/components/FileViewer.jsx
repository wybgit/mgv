import { useEffect, useState } from "preact/hooks";
import { X, Download, Box } from "lucide-preact";
import { GraphPane } from "./GraphPane.jsx";

/** 产物查看抽屉：json/npy/bin/txt 富预览，onnx 内嵌 netron，其余下载。 */
export function FileViewer({ jobId, file, onClose }) {
  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  if (!file) return null;
  const name = file.path.split("/").pop();
  const ext = name.slice(name.lastIndexOf(".")).toLowerCase();
  const src = `/api/jobs/${jobId}/files?path=${encodeURIComponent(file.path)}`;

  return (
    <div class="fv-mask" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div class="fv">
        <header class="fv-head">
          <Box size={16} />
          <b class="mono">{file.path.split("/").slice(-3).join("/")}</b>
          <span class="dim fv-size">{fmtSize(file.size)}</span>
          <span class="grow" />
          <a class="btn tiny" href={`${src}&mode=download`} download><Download size={13} /> 下载</a>
          <button class="icon-btn" onClick={onClose} title="关闭 (Esc)"><X size={16} /></button>
        </header>
        <div class="fv-body">
          {ext === ".onnx" ? <NetronView src={src} name={name} />
            : ext === ".npy" ? <NpyView src={src} />
            : ext === ".json" ? <JsonView src={src} />
            : ext === ".bin" ? <BinView src={src} />
            : ext === ".dot" ? <DotView jobId={jobId} file={file} />
            : ext === ".om" ? <div class="empty">om 模型为 NPU 专用格式，请下载后用 ATC 工具链查看</div>
            : <TxtView src={src} />}
        </div>
      </div>
    </div>
  );
}

function fmtSize(n) {
  if (n == null) return "";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

function useFetchJson(src) {
  const [data, setData] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    let alive = true;
    setData(null); setErr(null);
    fetch(src).then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
      .then((d) => alive && setData(d))
      .catch((e) => alive && setErr(String(e)));
    return () => { alive = false; };
  }, [src]);
  return { data, err };
}

/** ONNX → netron 内嵌（本地 /netron 静态前端，?url= 加载模型字节）。 */
function NetronView({ src, name }) {
  const url = `/netron/index.html?url=${encodeURIComponent(src)}&identifier=${encodeURIComponent(name)}`;
  return (
    <iframe src={url} class="netron-frame" title="netron" />
  );
}

function NpyView({ src }) {
  const { data, err } = useFetchJson(src);
  if (err) return <div class="err">加载失败 {err}</div>;
  if (!data) return <Loading />;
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
  const { data, err } = useFetchJson(src);
  const [folded, setFolded] = useState(false);
  if (err) return <div class="err">加载失败 {err}</div>;
  if (!data) return <Loading />;
  const payload = data.kind ? data : data.data ?? data; // 兼容 kind 包装
  return (
    <div class="json-view">
      <div class="json-toolbar">
        <button class="btn tiny" onClick={() => setFolded(!folded)}>{folded ? "展开全部" : "折叠"}</button>
        <button class="btn tiny" onClick={() => navigator.clipboard?.writeText(JSON.stringify(payload, null, 2))}>复制</button>
      </div>
      <pre class="term json-code" dangerouslySetInnerHTML={{ __html: jsonHighlight(payload, folded) }} />
    </div>
  );
}

function BinView({ src }) {
  const { data, err } = useFetchJson(src);
  if (err) return <div class="err">加载失败 {err}</div>;
  if (!data) return <Loading />;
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
  const [text, setText] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    let alive = true;
    fetch(src).then((r) => (r.ok ? r.text() : Promise.reject(r.status)))
      .then((t) => alive && setText(t))
      .catch((e) => alive && setErr(String(e)));
    return () => { alive = false; };
  }, [src]);
  if (err) return <div class="err">加载失败 {err}</div>;
  if (text == null) return <Loading />;
  return <pre class="term txt-view">{cleanLog(text)}</pre>;
}

/** ATC 中间图 dot 文件 → GraphPane（图/源码切换 + 缩放）。 */
function DotView({ jobId, file }) {
  const fileSrc = `/api/jobs/${jobId}/files?path=${encodeURIComponent(file.path)}`;
  return (
    <GraphPane
      title={file.path.split("/").pop()}
      dotUrl={fileSrc}
      fetchSvg={async () => {
        const r = await fetch(`/api/jobs/${jobId}/render-dot?path=${encodeURIComponent(file.path)}`);
        if (!r.ok) throw new Error(await r.text().catch(() => `HTTP ${r.status}`));
        return r.text();
      }} />
  );
}

const ANSI_RE = /\[[0-9;]*m/g;
export function cleanLog(text) {
  return text.replace(ANSI_RE, "").replace(/\r/g, "\n").replace(/\n{3,}/g, "\n\n");
}

function Loading() {
  return <div class="empty">加载中…</div>;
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
