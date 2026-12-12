"""Verify planned model properties against the emitted ONNX and its sampled inputs."""

from __future__ import annotations

from hashlib import sha256
import json
import math
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
import onnx
from onnx import defs, helper, numpy_helper
from pydantic import BaseModel, ConfigDict, Field, model_validator

Number = Annotated[float, Field(allow_inf_nan=False)]
TensorValue = int | Number
Scalar = int | Number | str


class TensorSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=128)
    shape: list[Annotated[int, Field(gt=0)]] = Field(max_length=16)
    dtype: str = Field(pattern=r"^[A-Z][A-Z0-9_]*$", max_length=32)
    values: list[TensorValue] | TensorValue | None = Field(default=None)
    value_range: tuple[Number, Number] | None = None

    @model_validator(mode="after")
    def preserve_tensor_value_type(self):
        if self.values is None:
            return self
        integer = self.dtype.startswith(("INT", "UINT"))
        sequence = isinstance(self.values, list)
        values = self.values if sequence else [self.values]
        if integer:
            if any(isinstance(value, float) and not value.is_integer() for value in values):
                raise ValueError(f"{self.dtype} 张量的固定数值必须为整数")
            normalized = [int(value) for value in values]
        else:
            normalized = [float(value) for value in values]
        self.values = normalized if sequence else normalized[0]
        return self


class NodeSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    op: str = Field(min_length=1, max_length=64)
    inputs: list[str] = Field(min_length=1, max_length=64)
    outputs: list[str] = Field(min_length=1, max_length=64)
    attrs: dict[str, Scalar | list[Scalar]] = Field(default_factory=dict, max_length=32)


class CaseContract(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    opset: int = Field(ge=7, le=17)
    inputs: list[TensorSpec] = Field(min_length=1, max_length=32)
    outputs: list[TensorSpec] = Field(min_length=1, max_length=32)
    initializers: list[TensorSpec] = Field(default_factory=list, max_length=128)
    nodes: list[NodeSpec] = Field(min_length=1, max_length=128)
    checks: list[str] = Field(default_factory=list, max_length=12)


def _value(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, onnx.TensorProto):
        copy = onnx.TensorProto()
        copy.CopyFrom(value)
        copy.name = ""
        return {"tensor_sha256": sha256(copy.SerializeToString()).hexdigest()}
    if isinstance(value, (tuple, list)):
        return [_value(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, (str, int, float)) or value is None:
        return value
    return str(value)


def _attributes(node, opset):
    result = {attr.name: _value(helper.get_attribute_value(attr)) for attr in node.attribute}
    if node.domain not in {"", "ai.onnx"}:
        return result
    try:
        schema = defs.get_schema(node.op_type, opset, "")
    except defs.SchemaError:
        return result
    for key, rule in schema.attributes.items():
        if key not in result and rule.default_value.type != onnx.AttributeProto.UNDEFINED:
            result[key] = _value(helper.get_attribute_value(rule.default_value))
    return result


def _tensor(value):
    tensor = value.type.tensor_type
    return {"name": value.name, "dtype": onnx.TensorProto.DataType.Name(tensor.elem_type),
            "shape": [dim.dim_value if dim.HasField("dim_value") else None for dim in tensor.shape.dim]}


def _same(expected, observed):
    if isinstance(expected, list):
        return isinstance(observed, list) and len(expected) == len(observed) and all(
            _same(left, right) for left, right in zip(expected, observed))
    if isinstance(expected, float):
        return isinstance(observed, (int, float)) and math.isclose(expected, observed, rel_tol=1e-6, abs_tol=1e-7)
    return expected == observed


def signature(payload):
    return sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _scalar_if_single(value):
    return value[0] if isinstance(value, list) and len(value) == 1 else value


def contract_key(contract):
    if not contract:
        return None
    constants = {item["name"]: item for item in contract["initializers"]}
    order = dict.fromkeys(name for node in contract["nodes"] for name in node["inputs"] if name in constants)
    ordered_constants = [constants[name] for name in [*order, *sorted(constants.keys() - order.keys())]]
    io = contract["inputs"], ordered_constants, contract["outputs"]
    names = {item["name"]: f"t{group}:{index}" for group, tensors in enumerate(io)
             for index, item in enumerate(tensors)}
    for index, node in enumerate(contract["nodes"]):
        for port, output in enumerate(node["outputs"]):
            names.setdefault(output, f"node{index}:{port}")
    return signature({
        "opset": contract["opset"], "tensors": [[{k: _scalar_if_single(v) if k == "values" else v
                                                for k, v in item.items() if k != "name" and v is not None}
                                               for item in tensors] for tensors in io],
        "nodes": [{**node, "inputs": [names.get(name, name) for name in node["inputs"]],
                   "outputs": [names.get(name, name) for name in node["outputs"]]} for node in contract["nodes"]],
    })


def inspect_model(path: Path, ir=None):
    model = onnx.load(path, load_external_data=False)
    graph = model.graph
    opset = next((item.version for item in model.opset_import if item.domain in {"", "ai.onnx"}), 0)
    initializers = {item.name: item for item in graph.initializer}
    inputs = [_tensor(item) for item in graph.input if item.name not in initializers]
    outputs = [_tensor(item) for item in graph.output]
    nodes = [{"op": node.op_type, "inputs": list(node.input), "outputs": list(node.output),
              "attrs": _attributes(node, opset)} for node in graph.node]
    constants = [{"name": t.name, "shape": list(t.dims), "dtype": onnx.TensorProto.DataType.Name(t.data_type)}
                 for t in initializers.values()]
    model_spec = {"opset": opset, "inputs": inputs, "outputs": outputs, "initializers": constants, "nodes": nodes}
    data = {}
    for node in (ir or {}).get("Nodes", []):
        for item in node["Inputs"]:
            name = item["Name"]
            if name in initializers or any(tensor["name"] == name for tensor in inputs):
                data.setdefault(name, {key: _scalar_if_single(item[key]) if key == "Data_Value" else item[key]
                                       for key in ("Data_Value", "Data_Range") if key in item})
    for item in inputs + constants:
        if item["name"] in data:
            item["sampling"] = data[item["name"]]
    factors = {"opset": opset,
               "inputs": [{"shape": item["shape"], "dtype": item["dtype"]} for item in inputs],
               "operators": [{key: node[key] for key in ("op", "attrs")} for node in nodes][:24]}
    return model_spec, initializers, {"signature": contract_key(model_spec), "factors": factors}


def verify_contract(contract, observed, initializers, input_dir):
    errors = []

    def compare(field, expected, actual):
        if not _same(expected, actual):
            errors.append({"field": field, "expected": expected, "actual": actual})

    def compare_tensor(field, target, actual):
        for key in ("name", "shape", "dtype"):
            compare(f"{field}.{key}", target[key], actual.get(key))
        if target.get("values") is None and target.get("value_range") is None:
            return
        if field.startswith("outputs["):
            errors.append({"field": field, "expected": "数值断言由推理阶段执行", "actual": "ONNX 接口规格包含数值约束"})
            return
        name = actual["name"]
        if name in initializers:
            values = numpy_helper.to_array(initializers[name])
        else:
            values = np.load(input_dir / f"{name}.npy", allow_pickle=False)
        if (expected := target.get("values")) is not None:
            flat = values.flatten()
            exact = target["dtype"].startswith(("INT", "UINT"))
            wanted = np.asarray(_scalar_if_single(expected), dtype=object if exact else None)
            same_count = not wanted.ndim or len(wanted) == len(flat)
            matches = same_count and (
                np.all(flat == wanted) if exact else np.allclose(flat, wanted, rtol=1e-6, atol=1e-7)
            )
            if not matches:
                errors.append({"field": f"{field}.values", "expected": expected, "actual": flat[:12].tolist()})
        if bounds := target.get("value_range"):
            actual_range = [float(values.min()), float(values.max())] if values.size else []
            if not len(actual_range) or not (bounds[0] <= actual_range[0] <= actual_range[1] <= bounds[1]):
                errors.append({"field": f"{field}.value_range", "expected": bounds, "actual": actual_range})

    compare("opset", contract["opset"], observed["opset"])
    for group in ("inputs", "outputs"):
        compare(f"{group}.count", len(contract[group]), len(observed[group]))
        for i, (target, actual) in enumerate(zip(contract[group], observed[group])):
            compare_tensor(f"{group}[{i}]", target, actual)
    constants = {item["name"]: item for item in observed["initializers"]}
    for target in contract["initializers"]:
        field = f"initializers.{target['name']}"
        if target["name"] in constants:
            compare_tensor(field, target, constants[target["name"]])
        else:
            compare(field, "present", None)
    compare("nodes.count", len(contract["nodes"]), len(observed["nodes"]))
    for i, (target, actual) in enumerate(zip(contract["nodes"], observed["nodes"])):
        for key in ("op", "inputs", "outputs"):
            compare(f"nodes[{i}].{key}", target[key], actual[key])
        for key, value in target["attrs"].items():
            compare(f"nodes[{i}].attrs.{key}", value, actual["attrs"].get(key))
    return errors
