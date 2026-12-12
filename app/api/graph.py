"""图可视化端点：IR DSL → dot → SVG（graphviz 系统二进制，零 python 依赖）。

GET /api/jobs/{job_id}/cases/{case_id}/graph?attempt=N&format=svg|dot&model=ir|onnx
"""
from __future__ import annotations

import json
import asyncio
import shutil
import subprocess
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response, PlainTextResponse

from ..config import JOBS_DIR
from ..dsl.onnx_graph import ONNX_GRAPH_MAX_NODES, ONNX_GRAPH_SNAPSHOT, onnx_graph_ir

router = APIRouter()

PALETTE = {
    "Conv": "#3d5afe", "Relu": "#0e8a5f", "Sigmoid": "#0e8a5f", "Tanh": "#0e8a5f",
    "Softmax": "#0e8a5f", "MatMul": "#9a6200", "Add": "#9a6200", "Mul": "#9a6200",
    "Sub": "#9a6200", "Div": "#9a6200", "Concat": "#0e7490",
    "BatchNormalization": "#3d5afe", "MaxPool": "#0e7490", "AveragePool": "#0e7490",
    "Reshape": "#57677c", "Transpose": "#57677c", "Squeeze": "#57677c",
    "Unsqueeze": "#57677c", "Cast": "#57677c", "Gemm": "#9a6200",
}

_MAX_NODES = ONNX_GRAPH_MAX_NODES


def _safe_case_dir(job_id: str, case_id: str, attempt: int | None) -> Path:
    base = (JOBS_DIR / job_id / "cases" / case_id).resolve()
    if not (base.exists() and JOBS_DIR.resolve() in base.parents):
        raise HTTPException(404, "case not found")
    if attempt is not None:
        d = base / f"attempt_{attempt}"
        if d.exists():
            return d
        raise HTTPException(404, "attempt not found")
    cands = sorted(base.glob("attempt_*"), key=lambda p: int(p.name.split("_")[-1]))
    if not cands:
        raise HTTPException(404, "no attempts")
    return cands[-1]


def _tname(t) -> str:
    return t["Name"] if isinstance(t, dict) else str(t)


def _tshape(t) -> str:
    return t.get("Shape", "") if isinstance(t, dict) else ""


def _tensor_flow_edges(ir: dict) -> list[tuple[str, str, str]]:
    """生产节点 --tensor--> 消费节点 边集（含模型输入/输出/离线权重参数）。"""
    producer: dict[str, tuple[str, str]] = {}
    for node in ir.get("Nodes", []):
        for t in node.get("Outputs", []):
            producer[_tname(t)] = (node.get("Node_Name", "?"), _tshape(t))
    edges = []
    inputs = {_tname(t) for t in ir.get("Model_Inputs", [])}
    for node in ir.get("Nodes", []):
        nn = node.get("Node_Name", "?")
        for t in node.get("Inputs", []):
            name = _tname(t)
            if name in inputs:
                edges.append((f"IN::{name}", nn, _tshape(t)))
            elif name in producer:
                edges.append((producer[name][0], nn, _tshape(t) or producer[name][1]))
            else:
                # 未在 Model_Inputs 声明的张量（权重/偏置等 Offline 参数）
                edges.append((f"P::{name}", nn, _tshape(t)))
    for t in ir.get("Model_Outputs", []):
        name = _tname(t)
        if name in producer:
            edges.append((producer[name][0], f"OUT::{name}",
                          _tshape(t) or producer[name][1]))
    return edges


def _quote(value) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def ir_to_dot(ir: dict, *, compact: bool = False, node_shapes: bool = False) -> str:
    """IR DSL → graphviz dot（张量为边、算子为节点的数据流图）。"""
    lines = [
        "digraph IR {",
        '  rankdir=TB; bgcolor="transparent"; splines=polyline; nodesep=0.20; ranksep=0.27; pad=0.12;',
        '  node [shape=box style="rounded,filled" fontname="Helvetica" fontsize=10 '
        'color="#cbd5e1" fillcolor="#ffffff" fontcolor="#24344a" margin="0.11,0.07" height=0.27];',
        '  edge [color="#8292a8" fontcolor="#55657a" fontname="Helvetica" fontsize=8 arrowsize=0.56];',
    ]
    for kind, tensors, fill, border in (
        ("IN", ir.get("Model_Inputs", []), "#e8f0ff", "#6081bb"),
        ("OUT", ir.get("Model_Outputs", []), "#e7f5ef", "#458a74"),
    ):
        for tensor in tensors:
            name = _tname(tensor)
            label = name if compact else f"{name}\n{_tshape(tensor)}"
            lines.append(f'  {_quote(f"{kind}::{name}")} '
                         f'[fillcolor="{fill}" color="{border}" label={_quote(label)}];')
    for node in ir.get("Nodes", []):
        name = node.get("Node_Name", "?")
        op = node.get("Op_Type", "?")
        color = PALETTE.get(op, "#57677c")
        raw_attrs = node.get("Attributes") or []
        pairs = raw_attrs.items() if isinstance(raw_attrs, dict) else (
            (a.get("Name"), a.get("Value")) for a in raw_attrs
        )
        attrs = [f"{key}={value}" for key, value in pairs if value is not None]
        label = f"{op}\n{name}"
        if node_shapes:
            for key, title in (("Inputs", "in"), ("Outputs", "out")):
                tensors = node.get(key, [])
                if tensors:
                    label += "\n" + "\n".join(
                        f"{title}: {_tname(t)[:40]} [{_tshape(t) or '?'}]" for t in tensors)
        if attrs and not compact:
            label += "\n" + "\n".join(attrs)
        lines.append(f'  {_quote(name)} [color="{color}" label={_quote(label)}];')
    parameters = set()
    for src, dst, shape in _tensor_flow_edges(ir):
        if src.startswith("P::"):
            if compact or node_shapes:
                continue
            if src not in parameters:
                parameters.add(src)
                lines.append(f'  {_quote(src)} [style="dashed,filled" fillcolor="#edf0f5" '
                             f'label={_quote(src[3:])}];')
        label = "" if compact or node_shapes or not shape else f" [label={_quote(shape)}]"
        lines.append(f'  {_quote(src)} -> {_quote(dst)}{label};')
    lines.append("}")
    return "\n".join(lines)


def dot_to_svg(dot_src: str) -> bytes:
    if not shutil.which("dot"):
        raise HTTPException(500, "graphviz dot 不可用")
    p = subprocess.run(["dot", "-Tsvg"], input=dot_src.encode(), capture_output=True, timeout=15)
    if p.returncode != 0:
        raise HTTPException(500, f"dot 渲染失败: {p.stderr.decode()[:200]}")
    return p.stdout


def create_graph_router() -> APIRouter:
    r = APIRouter()

    @r.get("/api/jobs/{job_id}/cases/{case_id}/graph")
    async def case_graph(job_id: str, case_id: str,
                         attempt: int | None = Query(None),
                         format: str = Query("svg"),
                         compact: bool = Query(False),
                         model: str = Query("ir", pattern="^(ir|onnx)$")):
        d = _safe_case_dir(job_id, case_id, attempt)
        ir_p = d / ("onnx_build/model.onnx" if model == "onnx" else "generate/ir.json")
        if model == "onnx" and not ir_p.is_file():
            ir_p = d / ONNX_GRAPH_SNAPSHOT
        if not ir_p.exists():
            raise HTTPException(404, "图产物不存在或已清理")
        try:
            ir = (await asyncio.to_thread(onnx_graph_ir, ir_p) if ir_p.suffix == ".onnx"
                  else json.loads(ir_p.read_text("utf-8")))
        except FileNotFoundError as exc:
            raise HTTPException(404, "图产物已清理，请刷新后查看") from exc
        if ir is None or len(ir.get("Nodes", [])) > _MAX_NODES:
            raise HTTPException(413, f"节点数超过 {_MAX_NODES}，不渲染")
        dot_src = ir_to_dot(ir, compact=compact, node_shapes=model == "onnx" and not compact)
        if format == "dot":
            return PlainTextResponse(dot_src, media_type="text/plain; charset=utf-8")
        svg = await asyncio.to_thread(dot_to_svg, dot_src)
        return Response(svg, media_type="image/svg+xml",
                        headers={"Cache-Control": "no-store"})

    @r.get("/api/jobs/{job_id}/render-dot")
    async def render_dot(job_id: str, path: str = Query(...)):
        """渲染任务目录内任意 .dot 文件（ATC 中间图 cnn_net_tree 等）为 SVG。"""
        base = (JOBS_DIR / job_id).resolve()
        target = (base / path).resolve()
        if not (base in target.parents and target.is_file() and target.suffix == ".dot"):
            raise HTTPException(400, "非法 dot 路径")
        src = target.read_text("utf-8", errors="replace")
        if len(src) > 2_000_000:
            raise HTTPException(413, "dot 文件过大，不渲染")
        svg = dot_to_svg(src)
        return Response(svg, media_type="image/svg+xml",
                        headers={"Cache-Control": "no-store"})

    return r
