"""Assay small, fixed FP32 models for an exact Docker image and requested platform."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from typing import Literal
from weakref import WeakValueDictionary

import numpy as np
import onnx
from onnx.helper import get_attribute_value

from .. import config
from ..compare import compare_arrays
from ..dsl.golden import run_golden
from ..dsl.ir2onnx import convert
from ..stages.compare import match_output_dumps
from ..tools.mindcmd_adapter import ToolError, resolve_image, validate_image
from .campaign import _sha256
from .spec import ConvCase, build_ir
from .target import Target, target_evidence

Recipe = Literal[
    "conv", "conv_relu", "grouped_conv", "dual_input_sub", "dual_output_conv",
    "asymmetric_conv", "maxpool",
]
RECIPE_VERSION = 1
MAX_HISTORY = 128
RECIPES = {
    "conv": "FP32 Conv 基线",
    "conv_relu": "FP32 Conv → Relu",
    "grouped_conv": "FP32 分组 Conv（group=2）",
    "dual_input_sub": "FP32 Sub（双输入，顺序 Z、A）",
    "dual_output_conv": "FP32 并行 Conv（同输入，双输出）",
    "asymmetric_conv": "FP32 Conv（步长 2，非对称填充）",
    "maxpool": "FP32 MaxPool（2×3 窗口）",
}
_LOCKS: WeakValueDictionary = WeakValueDictionary()


def _probe_path() -> Path:
    return config.DATA_DIR / "toolchain-probes.json"


def load_probe_records() -> list[dict]:
    try:
        stored = json.loads(_probe_path().read_text("utf-8"))
    except (ValueError, OSError):
        return []
    if not isinstance(stored, dict):
        return []
    if stored.get("version") == 2:
        rows = stored.get("records", [])
        return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
    # The previous file kept one baseline per platform.
    return [{"recipe": "conv", "recipe_version": 0, **record}
            for record in stored.values() if isinstance(record, dict)]


def load_probes() -> dict:
    """Compatibility view of the latest baseline for each target."""
    return {row["requested_soc"]: row for row in reversed(load_probe_records()) if row.get("recipe") == "conv"}


def _key(row: dict) -> tuple:
    subject = row.get("image_id") or row.get("image")
    return row.get("requested_soc"), subject, row.get("recipe")


def _save_probe(row: dict) -> dict:
    records = [item for item in load_probe_records() if _key(item) != _key(row)]
    config.write_json(_probe_path(), {"version": 2, "records": [row, *records][:MAX_HISTORY]})
    return row


def probe_evidence(target: str, image_id: str) -> list[dict]:
    return [row for row in load_probe_records()
            if row.get("requested_soc") == target and row.get("image_id") == image_id]


async def baseline_evidence(target: str, image: str) -> dict:
    try:
        image_id = await resolve_image(image)
    except ToolError:
        return {}
    return next((row for row in probe_evidence(target, image_id)
                 if row.get("recipe") == "conv" and row.get("ok")), {})


def _recipe_ir(recipe: Recipe) -> dict:
    if recipe == "grouped_conv":
        return build_ir(ConvCase((8, 12), 4, 4, 3, 1, 1, 2, "same"))
    if recipe == "asymmetric_conv":
        return build_ir(ConvCase((8, 12), 3, 4, 3, 2, 1, 1, "same"))
    if recipe == "maxpool":
        return {
            "Case_Name": "maxpool-2x3-s2",
            "Case_Purpose": "验证静态 FP32 NCHW 输入上的矩形最大池化窗口与步长",
            "Opset": 13,
            "Model_Inputs": ["X"],
            "Model_Outputs": ["Y"],
            "Nodes": [{
                "Node_Name": "maxpool", "Op_Type": "MaxPool",
                "Attributes": {"kernel_shape": [2, 3], "strides": [2, 2], "pads": [0, 0, 0, 0]},
                "Inputs": [{"Name": "X", "Shape": "1,3,8,12", "Data_Type": "float32",
                            "Data_Format": "Online", "Data_Range": [-1.0, 1.0]}],
                "Outputs": [{"Name": "Y", "Shape": "1,3,4,5", "Data_Type": "float32"}],
            }],
        }
    spec = ConvCase((8, 12), 3, 4, 3, 1, 1, 1, "same",
                    activation="Relu" if recipe == "conv_relu" else None)
    model = build_ir(spec)
    if recipe == "dual_input_sub":
        tensor = {"Shape": "1,3,8,12", "Data_Type": "float32", "Data_Format": "Online"}
        model.update(Model_Inputs=["Z", "A"], Nodes=[{
            "Node_Name": "sub", "Op_Type": "Sub", "Attributes": {},
            "Inputs": [{**tensor, "Name": "Z", "Data_Range": [0.2, 0.5]},
                       {**tensor, "Name": "A", "Data_Range": [0.6, 0.9]}],
            "Outputs": [{**tensor, "Name": "Y"}],
        }])
    elif recipe == "dual_output_conv":
        first = model["Nodes"][0]
        first["Outputs"][0]["Name"] = "Y0"
        second = deepcopy(first)
        second["Node_Name"] = "conv_2"
        second["Inputs"][1]["Name"] = "W2"
        second["Outputs"][0]["Name"] = "Y1"
        model["Nodes"].append(second)
        model["Model_Outputs"] = ["Y0", "Y1"]
    return model


def _prepare(path: Path, recipe: Recipe):
    path.mkdir(parents=True, exist_ok=True)
    spec = _recipe_ir(recipe)
    model = convert(spec, path, seed=121)
    names = spec["Model_Inputs"]
    inputs = {name: np.load(path / "input" / f"{name}.npy", allow_pickle=False) for name in names}
    reference = run_golden(model, inputs, path / "golden")
    inputs_bin = [path / f"{name}.bin" for name in names]
    for binary in inputs_bin:
        copyfile(path / "input" / binary.name, binary)
    graph = onnx.load(model, load_external_data=False).graph
    fixture = {
        "model_sha256": _sha256(model),
        "inputs": [{"name": name, "shape": list(value.shape), "dtype": value.dtype.name}
                   for name, value in inputs.items()],
        "outputs": [{"name": name, "shape": list(value.shape), "dtype": value.dtype.name}
                    for name, value in reference.items()],
        "nodes": [{
            "name": node.name, "op_type": node.op_type,
            "attributes": {attribute.name: get_attribute_value(attribute) for attribute in node.attribute},
        } for node in graph.node],
    }
    return model, inputs_bin, reference, fixture


def _precision(path: Path, golden: dict, report: dict) -> dict:
    files = [Path(file) for file in report.get("sim_dumps") or [report["sim_dump"]]]
    matched = match_output_dumps([path / f"{name}.npy" for name in golden], files)
    shapes = report.get("sim_output_shapes") or {}
    outputs = {}
    for name, reference in golden.items():
        scores = compare_arrays(reference, np.fromfile(matched[name], dtype=np.float32))
        shape = shapes.get(name)
        if shape is None and len(golden) == len(shapes) == 1:
            shape = next(iter(shapes.values()))
        outputs[name] = {key: scores[key] for key in ("cosine", "max_abs", "pass")}
        outputs[name]["shape_matches"] = list(reference.shape) == shape if shape is not None else None
        if outputs[name]["shape_matches"] is False:
            outputs[name]["pass"] = False
    return {"cosine": min((item["cosine"] for item in outputs.values() if item["cosine"] is not None), default=None),
            "max_abs": max((item["max_abs"] for item in outputs.values() if item["max_abs"] is not None), default=None),
            "pass": all(item["pass"] for item in outputs.values()), "outputs": outputs}


async def probe_backend(manager, target: Target, image: str | None = None, *,
                        refresh: bool = False, recipe: Recipe = "conv") -> dict:
    image = validate_image(image or config.load_settings()["npu"]["profiles"][target]["image"])
    record = {"image": image, "requested_soc": target, "tested_at": datetime.now(timezone.utc).isoformat(),
              "capability": RECIPES[recipe], "recipe": recipe, "recipe_version": RECIPE_VERSION,
              "ok": False, "phase": "environment"}
    try:
        image_id = await resolve_image(image)
    except ToolError as exc:
        return _save_probe({**record, "failure": "environment_error", "error": str(exc)})
    record["image_id"] = image_id
    key = _key(record)
    lock = _LOCKS.setdefault((id(manager), *key), asyncio.Lock())
    async with lock:
        cached = next((row for row in probe_evidence(target, image_id) if row.get("recipe") == recipe), None)
        if not refresh and cached and cached["ok"] and cached.get("recipe_version") == RECIPE_VERSION:
            return {**cached, "image": image, "cached": True}
        async with manager.pools.docker:
            with TemporaryDirectory(prefix="mgv-toolchain-probe-") as directory:
                path = Path(directory)
                output = path / "npu"
                log = output / "oneclick.log"
                try:
                    record["phase"] = "prepare"
                    model, inputs, golden, fixture = await asyncio.to_thread(_prepare, path / "model", recipe)
                    record["fixture"] = fixture
                    record["phase"] = "compile_and_simulate"
                    report = await asyncio.wait_for(manager.tool.compile_and_sim(
                        model, inputs, output, soc=target, image=image_id), timeout=120)
                    record["phase"] = "compare"
                    metrics = _precision(path / "model" / "golden", golden, report)
                    record["precision"] = metrics
                    if not metrics["pass"]:
                        record.update(failure="precision_error", error="固定探针模型精度校验失败")
                except ValueError as exc:
                    record.update(failure="probe_validation_error", error=str(exc))
                except (ToolError, TimeoutError, OSError) as exc:
                    record.update(failure=getattr(exc, "status", "tool_fault"),
                                  error=str(exc) or "固定探针模型在 120 秒内未完成")
                record.update(target_evidence(log, target))
                if log.is_file():
                    with log.open(encoding="utf-8", errors="replace") as stream:
                        for line in stream:
                            if line.startswith("MGV_MINDCMD_VERSION "):
                                version = line.removeprefix("MGV_MINDCMD_VERSION ").strip()
                                record["mindcmd_version"] = version.removeprefix("MindCmd version: ").strip()
                                break
                if record["target_attestation"] == "mismatch":
                    observed = "、".join(record["observed_targets"])
                    record.update(phase="target", failure="target_mismatch", error=f"要求 {target}，实际 {observed}")
                elif record["target_attestation"] != "match" and "failure" not in record:
                    record.update(phase="target", failure="target_unknown", error="实际 ATC SoC 无法核验")
                record["ok"] = "failure" not in record
                if record["ok"]:
                    record["phase"] = "completed"
            return _save_probe(record)
