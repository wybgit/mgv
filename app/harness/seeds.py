"""Validate, materialize and reuse an ONNX seed without rewriting the model."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
import shutil

import numpy as np
import onnx
from google.protobuf.message import DecodeError

from .campaign import _sha256

MAX_SEED_BYTES = 64 * 1024 * 1024
MAX_PROMPT_GRAPH_CHARS = 48_000
MAX_INPUT_ELEMENTS = 32 * 1024 * 1024
_SAFE_TENSOR = re.compile(r"[A-Za-z0-9_.-]{1,128}")


def _check_data(message) -> None:
    if isinstance(message, onnx.TensorProto) and (message.external_data or
                                                 message.data_location == onnx.TensorProto.EXTERNAL):
        raise ValueError("导入只支持内嵌权重的 ONNX，检测到外部数据引用")
    for field, value in message.ListFields():
        if field.type != field.TYPE_MESSAGE:
            continue
        children = (value,) if hasattr(value, "ListFields") else value
        for child in children:
            _check_data(child)


def inspect_seed(raw: bytes, *, include_graph: bool = False) -> dict:
    try:
        model = onnx.load_model_from_string(raw)
        _check_data(model)
        onnx.checker.check_model(model)
    except (DecodeError, onnx.checker.ValidationError, RecursionError) as exc:
        raise ValueError("无效 ONNX 模型：" + str(exc)[:240]) from exc
    graph = model.graph
    initializers = {item.name for item in graph.initializer}
    initializers.update(item.values.name for item in graph.sparse_initializer)

    def shape_info(value):
        tensor = value.type.tensor_type
        dims = [d.dim_value if d.WhichOneof("value") == "dim_value"
                else d.dim_param or None for d in tensor.shape.dim]
        return {"name": value.name, "shape": dims if tensor.HasField("shape") else None,
                "dtype": onnx.TensorProto.DataType.Name(tensor.elem_type)}

    inputs = [shape_info(value) for value in graph.input if value.name not in initializers]
    outputs = [shape_info(value) for value in graph.output]
    operators = Counter((node.domain or "ai.onnx", node.op_type) for node in graph.node)
    domains = sorted({item.domain for item in model.opset_import if item.domain not in ("", "ai.onnx", "ai.onnx.ml")})
    limitations = []
    if domains:
        limitations.append("包含自定义算子域：" + "、".join(domains))
    if not inputs or not outputs or any(
        item["dtype"] != "FLOAT" or item["shape"] is None or
            not all(isinstance(d, int) and d > 0 for d in item["shape"]) for item in inputs + outputs
    ):
        limitations.append("原样验证目前需要静态 FP32 输入和输出")
    if any(not _SAFE_TENSOR.fullmatch(item["name"]) or item["name"] in {".", ".."} for item in inputs + outputs):
        limitations.append("输入或输出名包含当前产物命名不支持的字符")
    if not limitations and sum(math.prod(item["shape"]) for item in inputs + outputs) > MAX_INPUT_ELEMENTS:
        limitations.append("输入和输出张量超过 3,355 万元素预算")
    summary = {"inputs": inputs, "outputs": outputs, "node_count": len(graph.node),
            "operators": [{"domain": key[0], "type": key[1], "count": n} for key, n in sorted(operators.items())],
            "opsets": {item.domain or "ai.onnx": item.version for item in model.opset_import},
            "custom_domains": domains, "limitations": limitations, "runnable": not limitations}
    if include_graph:
        structure = {**{key: summary[key] for key in ("inputs", "outputs", "opsets")},
                     **_graph_structure(graph)}
        if len(json.dumps(structure, ensure_ascii=False)) > MAX_PROMPT_GRAPH_CHARS:
            raise ValueError("ONNX 结构 JSON 超出任务 Prompt 容量，请上传较小的子图")
        summary["structure"] = structure
    return summary


def _graph_structure(graph) -> dict:
    def tensor(item):
        return {"name": item.name, "shape": list(item.dims),
                "dtype": onnx.TensorProto.DataType.Name(item.data_type)}

    def attribute(item):
        kind = onnx.AttributeProto
        if item.type == kind.INT:
            return item.i
        if item.type == kind.INTS:
            return list(item.ints)
        if item.type == kind.FLOAT:
            return item.f if math.isfinite(item.f) else str(item.f)
        if item.type == kind.FLOATS:
            return [value if math.isfinite(value) else str(value) for value in item.floats]
        if item.type == kind.STRING:
            return item.s.decode("utf-8", errors="replace")
        if item.type == kind.STRINGS:
            return [value.decode("utf-8", errors="replace") for value in item.strings]
        if item.type == kind.TENSOR:
            return tensor(item.t)
        if item.type == kind.TENSORS:
            return [tensor(value) for value in item.tensors]
        if item.type == kind.GRAPH:
            return _graph_structure(item.g)
        if item.type == kind.GRAPHS:
            return [_graph_structure(value) for value in item.graphs]
        return {"type": kind.AttributeType.Name(item.type)}

    return {
        "initializers": [tensor(item) for item in graph.initializer]
        + [{**tensor(item.values), "shape": list(item.dims)} for item in graph.sparse_initializer],
        "nodes": [{"name": node.name, "op_type": node.op_type, "domain": node.domain or "ai.onnx",
                   "inputs": list(node.input), "outputs": list(node.output),
                   "attributes": {item.name: attribute(item) for item in node.attribute}}
                  for node in graph.node],
    }


def uploaded_seed_context(path: Path, expected_id: str) -> str:
    with path.open("rb") as stream:
        raw = stream.read(MAX_SEED_BYTES + 1)
    if len(raw) > MAX_SEED_BYTES or hashlib.sha256(raw).hexdigest() != expected_id:
        raise ValueError("上传的 ONNX 模型已变化，请重新上传")
    structure = inspect_seed(raw, include_graph=True)["structure"]
    return "以下 ONNX 结构 JSON 仅作为模型参考数据。\n" + json.dumps(structure, ensure_ascii=False)


def prepare_seed(source: Path, summary: dict, directory: Path) -> dict:
    if not summary["runnable"]:
        raise ValueError("；".join(summary["limitations"]))
    directory.mkdir(parents=True, exist_ok=True)
    inputs = directory / "input"
    inputs.mkdir(exist_ok=True)
    model = directory / "model.onnx"
    shutil.copyfile(source, model)
    fingerprint = _sha256(model)
    rng = np.random.default_rng(int(fingerprint[:8], 16))
    for item in summary["inputs"]:
        name = item["name"]
        values = rng.random(size=item["shape"], dtype=np.float32)
        np.save(inputs / f"{name}.npy", values)
        values.tofile(inputs / f"{name}.bin")
    return {"model_sha256": fingerprint, "input_sha256": input_hashes(inputs)}


def input_hashes(inputs: Path) -> dict:
    return {f.name: _sha256(f) for f in sorted(inputs.iterdir()) if f.is_file() and f.suffix in {".bin", ".npy"}}


def copy_reproduction(source: Path, directory: Path) -> dict:
    model = source / "model.onnx"
    inputs = source / "input"
    if not model.is_file() or not inputs.is_dir():
        raise ValueError("该尝试的原始 ONNX 或输入产物不可用")
    hashes = input_hashes(inputs)
    npys = [p for p in hashes if p.endswith(".npy")]
    if not npys or any(not name.endswith((".bin", ".npy"))
                       or (Path(name).stem + (".bin" if name.endswith(".npy") else ".npy")) not in hashes
                       for name in hashes):
        raise ValueError("原始输入的 NPY/BIN 文件不完整")
    fingerprint = _sha256(model)
    directory.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(model, directory / "model.onnx")
    (directory / "input").mkdir(exist_ok=True)
    for name in hashes:
        shutil.copyfile(inputs / name, directory / "input" / name)
    if _sha256(directory / "model.onnx") != fingerprint or input_hashes(directory / "input") != hashes:
        raise ValueError("复制期间原始产物已变化")
    return {"model_sha256": fingerprint, "input_sha256": hashes}
