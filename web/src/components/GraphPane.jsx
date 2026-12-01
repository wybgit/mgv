import { useEffect, useRef, useState } from "preact/hooks";
import { ZoomIn, ZoomOut, Maximize2 } from "lucide-preact";

/** 通用图查看面板：SVG 渲染 + dot 源码切换 + 缩放（SVG 天然矢量，用 width 百分比缩放）。 */
export function GraphPane({ title, svgUrl, dotUrl, openUrl, fetchSvg, compact, controls }) {
  const [view, setView] = useState("graph"); // graph | dot
  const [svg, setSvg] = useState(null);
  const [dot, setDot] = useState(null);
  const [err, setErr] = useState(null);
  const [zoom, setZoom] = useState(null); // null = 适应容器宽度；数字 = width%

  const viewport = useRef(null);
  const [canvasWidth, setCanvasWidth] = useState(0);
  useEffect(() => {
    if (!compact || !viewport.current) return;
    const observer = new ResizeObserver(([entry]) => setCanvasWidth(entry.contentRect.width));
    observer.observe(viewport.current);
    return () => observer.disconnect();
  }, [compact, view, svg]);

  useEffect(() => {
    let alive = true;
    setSvg(null); setDot(null); setErr(null); setZoom(null);
    (fetchSvg ? fetchSvg() : fetch(svgUrl).then((r) => r.ok ? r.text() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((t) => alive && setSvg(t))
      .catch((e) => alive && setErr(String(e.message || e)));
    if (dotUrl) {
      fetch(dotUrl)
        .then((r) => (r.ok ? r.text() : Promise.reject(new Error(`HTTP ${r.status}`))))
        .then((t) => alive && setDot(t))
        .catch(() => {});
    }
    return () => { alive = false; };
  }, [svgUrl, dotUrl]);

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

  return (
    <div class={"graph-pane" + (compact ? " compact" : "")}>
      <div class="term-toolbar">
        <b class="dim term-title">{title}</b>
        <span class="grow" />
        {view === "graph" && svg && (
          <span class="chips small zoom-ctl">
            <button class="btn tiny" title="缩小" onClick={() => step(-15)}><ZoomOut size={12} /></button>
            <button class={"btn tiny" + (zoom == null ? " primary" : "")} onClick={() => setZoom(null)} title={compact ? "适应画布" : "适应宽度"}>
              <Maximize2 size={12} />
            </button>
            <button class="btn tiny" title="放大" onClick={() => step(15)}><ZoomIn size={12} /></button>
            <span class="dim mono zoom-val">{zoom == null ? "适应" : `${zoom}%`}</span>
          </span>
        )}
        <span class="chips small">
          <button class={"btn tiny" + (view === "graph" ? " primary" : "")} onClick={() => setView("graph")}>图</button>
          {dotUrl && <button class={"btn tiny" + (view === "dot" ? " primary" : "")} onClick={() => setView("dot")}>dot 源码</button>}
        </span>
        {controls}
        {openUrl && <a class="btn tiny" href={openUrl} target="_blank" rel="noreferrer">新窗口</a>}
      </div>
      {err && <div class="err mono">{err}</div>}
      {view === "graph" && !err && (
        svg && compact
          ? <div class="graph-body ir-canvas" ref={viewport}>
              <img alt={title} src={"data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg)}
                style={{ width: graphWidth == null ? undefined : graphWidth * (zoom ?? 100) / 100 }} />
            </div>
          : svg ? <div class="graph-body" dangerouslySetInnerHTML={{ __html: scaledSvg() }} />
          : <div class="dim">渲染中…</div>
      )}
      {view === "dot" && (
        dot
          ? <pre class="term json-code select-text">{dot}</pre>
          : <div class="dim">加载中…</div>
      )}
    </div>
  );
}
