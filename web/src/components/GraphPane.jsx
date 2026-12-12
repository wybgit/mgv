import { useEffect, useRef, useState } from "preact/hooks";
import { ZoomIn, ZoomOut, Maximize2 } from "lucide-preact";

function useGraphResource(url, kind) {
  const [request, setRequest] = useState(0);
  const [result, setResult] = useState(null);

  useEffect(() => {
    if (!url) return;
    const controller = new AbortController();
    fetch(url, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error("HTTP " + response.status);
        const text = await response.text();
        if (!text.trim() || response.headers.get("content-type")?.includes("text/html")) {
          throw new Error("响应内容为空或格式不正确");
        }
        if (kind === "svg" && new DOMParser().parseFromString(text, "image/svg+xml").documentElement.localName !== "svg") {
          throw new Error("响应中没有有效的 SVG");
        }
        if (!controller.signal.aborted) setResult({ url, request, text });
      })
      .catch((cause) => { if (!controller.signal.aborted) setResult({ url, request, error: cause.message }); });
    return () => controller.abort();
  }, [url, kind, request]);

  const current = result?.url === url && result?.request === request ? result : null;
  return { ...current, retry: () => setRequest((n) => n + 1) };
}

/** 通用图查看面板：SVG 渲染、DOT 源码和图缩放。 */
export function GraphPane({ title, svgUrl, dotUrl, openUrl, compact, controls }) {
  const [view, setView] = useState("graph");
  const graph = useGraphResource(svgUrl, "svg");
  const source = useGraphResource(view === "dot" ? dotUrl : null, "dot");
  const svg = graph.text;
  const dot = source.text;
  const [zoom, setZoom] = useState(null);

  const viewport = useRef(null);
  const [canvasWidth, setCanvasWidth] = useState(0);
  useEffect(() => {
    if (!compact || !viewport.current) return;
    const observer = new ResizeObserver(([entry]) => setCanvasWidth(entry.contentRect.width));
    observer.observe(viewport.current);
    return () => observer.disconnect();
  }, [compact]);

  useEffect(() => { setZoom(null); }, [svgUrl]);

  // 适应模式：保持 graphviz 原始尺寸，超宽由 CSS max-width 收缩；
  // 缩放模式：width 设百分比、height 放开为 auto（viewBox 保比例）
  const scaledSvg = () => {
    if (!svg) return "";
    if (zoom == null) return svg;
    return svg
      .replace(/(<svg[^>]*\swidth)="[^"]*"/i, `$1="${zoom}%"`)
      .replace(/(<svg[^>]*\sheight)="[^"]*"/i, '$1="auto"');
  };

  const dimensions = compact && svg?.match(/viewBox="[-.\d]+ [-.\d]+ ([.\d]+) ([.\d]+)"/);
  const graphWidth = dimensions
    ? Math.min(+dimensions[1] * 4 / 3, canvasWidth || 320, 236 * dimensions[1] / dimensions[2])
    : undefined;

  const step = (d) => {
    const current = zoom ?? 100;
    const next = compact ? Math.round(current * (d > 0 ? 1.5 : 2 / 3)) : current + d;
    const limit = compact && graphWidth ? Math.max(400, dimensions[1] * 200 / graphWidth) : 400;
    setZoom(Math.round(Math.min(limit, Math.max(25, next))));
  };

  const canZoom = view === "graph" && !!svg;
  const active = view === "dot" ? source : graph;
  const pendingOrError = active.error
    ? <div class="section-actions">
        <span class="err" role="alert">{view === "dot" ? "DOT 源码加载失败" : "计算图加载失败"}（{active.error}）</span>
        <button type="button" class="btn tiny" onClick={active.retry}>{view === "dot" ? "重试源码" : "重试计算图"}</button>
      </div>
    : <div class="dim" role="status">{view === "dot" ? "正在加载 DOT 源码…" : "正在渲染计算图…"}</div>;
  const sourceCode = dot && <pre class="term json-code select-text">{dot}</pre>;

  return (
    <div class={"graph-pane" + (compact ? " compact" : "")}>
      <div class="term-toolbar">
        <b class="dim term-title">{title}</b>
        <span class="grow" />
        {(compact || canZoom) && (
          <span class="chips small zoom-ctl">
            <button type="button" class="btn tiny" disabled={!canZoom} title="缩小" onClick={() => step(-15)}><ZoomOut size={12} /></button>
            <button type="button" class={"btn tiny" + (canZoom && zoom == null ? " primary" : "")} disabled={!canZoom} onClick={() => setZoom(null)} title={compact ? "适应画布" : "适应宽度"}>
              <Maximize2 size={12} />
            </button>
            <button type="button" class="btn tiny" disabled={!canZoom} title="放大" onClick={() => step(15)}><ZoomIn size={12} /></button>
            <span class="dim mono zoom-val">{zoom == null ? "适应" : `${zoom}%`}</span>
          </span>
        )}
        <span class="chips small" role="group" aria-label="图查看方式">
          <button type="button" class={"btn tiny" + (view === "graph" ? " primary" : "")}
            aria-pressed={view === "graph"} onClick={() => setView("graph")}>图</button>
          {dotUrl && <button type="button" class={"btn tiny" + (view === "dot" ? " primary" : "")}
            aria-pressed={view === "dot"} onClick={() => setView("dot")}>DOT 源码</button>}
        </span>
        {controls}
        {openUrl && <a class="btn tiny" href={openUrl} target="_blank" rel="noreferrer">新窗口</a>}
      </div>
      {compact ? <div class={"graph-body ir-canvas" + (view === "dot" ? " source-canvas" : "")} ref={viewport}>
        {view === "dot" ? sourceCode || pendingOrError : svg
          ? <img alt={title} src={"data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg)}
              style={{ width: graphWidth == null ? undefined : graphWidth * (zoom ?? 100) / 100 }} />
          : pendingOrError}
      </div> : view === "dot" ? sourceCode || pendingOrError : svg
        ? <div class="graph-body" dangerouslySetInnerHTML={{ __html: scaledSvg() }} />
        : pendingOrError}

    </div>
  );
}
