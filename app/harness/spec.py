"""Executable scope and independent ONNX checks for an FP32 Conv sweep."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations, product
from math import prod
from pathlib import Path
from typing import Annotated, Collection, Literal, Sequence

import onnx
from google.protobuf.message import DecodeError
from onnx import TensorProto, helper
from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_AXIS_VALUES = 16
MAX_COMBINATIONS = 4096
MAX_TENSOR_ELEMENTS = 128 * 1024**2
MAX_MACS = 16_000_000_000
MAX_SIDE = 4096
MAX_CHANNELS = 256
MAX_KERNEL = 15
MAX_STRIDE = 8
MAX_DILATION = 8

Padding = Literal["valid", "same"]
SpatialSide = Annotated[int, Field(strict=True, ge=1, le=MAX_SIDE)]
Channels = Annotated[int, Field(strict=True, ge=1, le=MAX_CHANNELS)]
KernelSide = Annotated[int, Field(strict=True, ge=1, le=MAX_KERNEL)]
Stride = Annotated[int, Field(strict=True, ge=1, le=MAX_STRIDE)]
Dilation = Annotated[int, Field(strict=True, ge=1, le=MAX_DILATION)]
IntTuple = tuple[int, ...]

AXIS_NAMES = (
    "resolutions", "input_channels", "output_channels", "kernel_sizes",
    "strides", "dilations", "groups", "paddings",
)


class ConvSweep(BaseModel):
    """Finite search space for Conv with one FP32 NCHW input and one output."""

    model_config = ConfigDict(extra="forbid")
    resolutions: list[tuple[SpatialSide, SpatialSide]] = Field(min_length=1, max_length=MAX_AXIS_VALUES)
    input_channels: list[Channels] = Field(min_length=1, max_length=MAX_AXIS_VALUES)
    output_channels: list[Channels] = Field(min_length=1, max_length=MAX_AXIS_VALUES)
    kernel_sizes: list[KernelSide] = Field(min_length=1, max_length=MAX_AXIS_VALUES)
    strides: list[Stride] = Field(min_length=1, max_length=MAX_AXIS_VALUES)
    dilations: list[Dilation] = Field(min_length=1, max_length=MAX_AXIS_VALUES)
    groups: list[Channels] = Field(min_length=1, max_length=MAX_AXIS_VALUES)
    paddings: list[Padding] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def _normalize_axes(self):
        for axis in AXIS_NAMES:
            order = _resolution_order if axis == "resolutions" else None
            setattr(self, axis, sorted(set(getattr(self, axis)), key=order))
        if self.combination_count > MAX_COMBINATIONS:
            raise ValueError(f"参数组合超过 {MAX_COMBINATIONS}，请缩小测试范围")
        return self

    @property
    def combination_count(self) -> int:
        return prod(len(getattr(self, axis)) for axis in AXIS_NAMES)


def _resolution_order(resolution: tuple[int, int]) -> tuple[int, int, int]:
    h, w = resolution
    return h * w, h, w


class _InfeasibleCase(ValueError):
    """The axis values are valid but cannot form a feasible Conv case."""


@dataclass(frozen=True)
class ConvCase:
    resolution: tuple[int, int]
    input_channels: int
    output_channels: int
    kernel_size: int
    stride: int
    dilation: int
    groups: int
    padding: Padding
    activation: Literal["Relu"] | None = None

    def __post_init__(self):
        if not isinstance(self.resolution, (tuple, list)) or len(self.resolution) != 2:
            raise ValueError("Conv resolution 必须包含高度和宽度")
        object.__setattr__(self, "resolution", tuple(self.resolution))
        h, w = self.resolution
        limits = (
            (h, MAX_SIDE), (w, MAX_SIDE), (self.input_channels, MAX_CHANNELS),
            (self.output_channels, MAX_CHANNELS), (self.kernel_size, MAX_KERNEL),
            (self.stride, MAX_STRIDE), (self.dilation, MAX_DILATION), (self.groups, MAX_CHANNELS),
        )
        if any(type(value) is not int or not 1 <= value <= cap for value, cap in limits):
            raise ValueError("Conv 用例的整数参数超出允许范围")
        if self.activation not in (None, "Relu"):
            raise ValueError("Conv 后置算子只支持 Relu")
        if self.padding not in ("valid", "same"):
            raise ValueError("Conv padding 仅支持 valid 和 same")
        if self.input_channels % self.groups or self.output_channels % self.groups:
            raise _InfeasibleCase("输入和输出通道必须能被 group 整除")
        if min(self.output_shape) < 1:
            raise _InfeasibleCase("卷积输出空间形状为空")
        if self.tensor_elements > MAX_TENSOR_ELEMENTS or self.macs > MAX_MACS:
            raise _InfeasibleCase("卷积用例超过张量元素数或计算量上限")

    @property
    def axes(self) -> tuple:
        return (self.resolution, self.input_channels, self.output_channels,
                self.kernel_size, self.stride, self.dilation, self.groups, self.padding)

    @property
    def key(self) -> str:
        h, w = self.resolution
        base = (f"conv-{h}x{w}-i{self.input_channels}-o{self.output_channels}-k{self.kernel_size}"
                f"-s{self.stride}-d{self.dilation}-g{self.groups}-{self.padding}")
        return base + ("-relu" if self.activation else "")

    @property
    def description(self) -> str:
        h, w = self.resolution
        op = "Conv + Relu" if self.activation else "Conv"
        return (f"FP32 NCHW {op} {h}×{w}，{self.input_channels}→{self.output_channels} 通道，"
                f"kernel={self.kernel_size}，stride={self.stride}，dilation={self.dilation}，"
                f"group={self.groups}，padding={self.padding}")

    @property
    def input_shape(self) -> IntTuple:
        return (1, self.input_channels, *self.resolution)

    @property
    def weight_shape(self) -> IntTuple:
        return (self.output_channels, self.input_channels // self.groups,
                self.kernel_size, self.kernel_size)

    @property
    def effective_kernel(self) -> int:
        return self.dilation * (self.kernel_size - 1) + 1

    def _spatial_axis(self, size: int) -> tuple[int, int, int]:
        if self.padding == "valid":
            return (size - self.effective_kernel) // self.stride + 1, 0, 0
        # SAME_UPPER assigns an odd extra padding element to the end of the axis.
        output = (size + self.stride - 1) // self.stride
        total = max(0, (output - 1) * self.stride + self.effective_kernel - size)
        return output, total // 2, total - total // 2

    @property
    def pads(self) -> IntTuple:
        _, top, bottom = self._spatial_axis(self.resolution[0])
        _, left, right = self._spatial_axis(self.resolution[1])
        return top, left, bottom, right

    @property
    def output_shape(self) -> IntTuple:
        oh, _, _ = self._spatial_axis(self.resolution[0])
        ow, _, _ = self._spatial_axis(self.resolution[1])
        return 1, self.output_channels, oh, ow

    @property
    def tensor_elements(self) -> int:
        return prod(self.input_shape) + prod(self.weight_shape) + prod(self.output_shape)

    @property
    def macs(self) -> int:
        return prod(self.output_shape) * (self.input_channels // self.groups) * self.kernel_size**2

    @property
    def onnx_attributes(self) -> dict:
        return {
            "kernel_shape": [self.kernel_size] * 2,
            "strides": [self.stride] * 2,
            "dilations": [self.dilation] * 2,
            "pads": list(self.pads),
            "group": self.groups,
        }


def enumerate_cases(sweep: ConvSweep, activation: Literal["Relu"] | None = None) -> list[ConvCase]:
    """Filter infeasible combinations and require each requested resolution to survive."""
    candidates = []
    resolutions = set()
    for values in product(*(getattr(sweep, axis) for axis in AXIS_NAMES)):
        try:
            case = ConvCase(*values, activation=activation)
        except _InfeasibleCase:
            continue
        candidates.append(case)
        resolutions.add(case.resolution)

    missed = [f"{h}×{w}" for h, w in sweep.resolutions if (h, w) not in resolutions]
    if missed:
        raise ValueError("以下分辨率无合法且满足资源上限的组合：" + "、".join(missed))
    return candidates


def _pairs(case: ConvCase) -> set[tuple]:
    return set(combinations(enumerate(case.axes), 2))


def pairwise_coverage(candidates: Sequence[ConvCase], seen_keys: Collection[str]) -> dict[str, int]:
    seen = set(seen_keys)
    all_pairs = set()
    covered = set()
    for case in candidates:
        pairs = _pairs(case)
        all_pairs.update(pairs)
        if case.key in seen:
            covered.update(pairs)
    return {"covered_pairs": len(covered), "total_pairs": len(all_pairs)}


def pick_batch(candidates: Sequence[ConvCase], seen_keys: Collection[str], limit: int,
               *, diagnostic_keys: Collection[str] = ()) -> list[ConvCase]:
    """Choose missing resolution endpoints, then greedily fill legal uncovered pairs."""
    if type(limit) is not int or limit < 1:
        raise ValueError("每批用例上限必须为正整数")
    seen = set(seen_keys)
    diagnostic = set(diagnostic_keys)
    ranked = sorted(candidates, key=lambda case: case.key)
    if not ranked:
        return []

    available = {}
    covered_pairs = set()
    covered_resolutions = set()
    for case in ranked:
        pairs = _pairs(case)
        if case.key in seen:
            covered_pairs.update(pairs)
            covered_resolutions.add(case.resolution)
        else:
            available[case.key] = case, pairs

    endpoints = sorted({case.resolution for case in ranked}, key=_resolution_order)
    batch = []
    for boundary in dict.fromkeys((endpoints[0], endpoints[-1])):
        if len(batch) == limit or boundary in covered_resolutions:
            continue
        candidate = max(
            (entry for entry in available.values() if entry[0].resolution == boundary),
            key=lambda entry: (len(entry[1] - covered_pairs), -entry[0].macs),
            default=None,
        )
        if candidate is not None:
            case, pairs = available.pop(candidate[0].key)
            batch.append(case)
            covered_pairs.update(pairs)
    while available and len(batch) < limit:
        best, pairs = max(available.values(), key=lambda entry:
                          (entry[0].key in diagnostic, len(entry[1] - covered_pairs)))
        available.pop(best.key)
        batch.append(best)
        covered_pairs.update(pairs)
    return batch


def build_ir(case: ConvCase) -> dict:
    """Materialize the verified case using the existing mgv JSON DSL."""
    def tensor(name: str, shape: IntTuple) -> dict:
        return {"Name": name, "Shape": ",".join(map(str, shape)), "Data_Type": "float32"}

    inputs = {**tensor("X", case.input_shape), "Data_Format": "Online", "Data_Range": [0.0, 1.0]}
    weight = {**tensor("W", case.weight_shape), "Data_Format": "Offline", "Data_Range": [-0.1, 0.1]}
    output = tensor("Y", case.output_shape)
    intermediate = tensor("ConvOutput", case.output_shape) if case.activation else output
    nodes = [{
        "Node_Name": "conv", "Op_Type": "Conv",
        "Inputs": [inputs, weight], "Outputs": [intermediate], "Attributes": case.onnx_attributes,
    }]
    if case.activation:
        nodes.append({"Node_Name": "relu", "Op_Type": "Relu", "Inputs": [intermediate], "Outputs": [output]})
    return {
        "Case_Name": case.key, "Case_Purpose": case.description, "Opset": 13,
        "Model_Inputs": ["X"], "Model_Outputs": ["Y"],
        "Nodes": nodes,
    }


def validate_onnx(case: ConvCase, path: str | Path) -> None:
    """Independently verify that the converted graph matches the original case."""
    try:
        model = onnx.load(path, load_external_data=False)
        onnx.checker.check_model(model)
    except (OSError, DecodeError, onnx.checker.ValidationError) as exc:
        raise ValueError(f"ONNX 检查失败：{exc}") from exc

    graph = model.graph
    if [(op.domain, op.version) for op in model.opset_import] != [("", 13)]:
        raise ValueError("ONNX opset 不符合规格（需要标准 opset 13）")
    expected_ops = ["Conv", "Relu"] if case.activation else ["Conv"]
    if [node.op_type for node in graph.node] != expected_ops or any(node.domain for node in graph.node):
        raise ValueError("ONNX 拓扑不符合 " + " → ".join(expected_ops) + " 规格")
    if len(graph.input) != 1 or len(graph.output) != 1 or len(graph.initializer) != 1:
        raise ValueError("ONNX 模型输入、输出或权重数量不符合规格")
    node = graph.node[0]
    expected_output = "ConvOutput" if case.activation else "Y"
    if list(node.input) != ["X", "W"] or list(node.output) != [expected_output]:
        raise ValueError("ONNX Conv 的输入连接或输出名不符合规格")
    if case.activation:
        relu = graph.node[1]
        if list(relu.input) != [expected_output] or list(relu.output) != ["Y"] or relu.attribute:
            raise ValueError("ONNX Relu 的输入连接或输出名不符合规格")
    for value, name, shape in ((graph.input[0], "X", case.input_shape),
                               (graph.output[0], "Y", case.output_shape)):
        tensor_type = value.type.tensor_type
        dims = tuple(d.dim_value if d.WhichOneof("value") == "dim_value" else None
                     for d in tensor_type.shape.dim)
        if (value.name, tensor_type.elem_type, dims) != (name, TensorProto.FLOAT, shape):
            raise ValueError(f"ONNX 张量 {name} 的名称、类型或形状不符合规格")
    weight = graph.initializer[0]
    if (weight.name, weight.data_type, tuple(weight.dims)) != ("W", TensorProto.FLOAT, case.weight_shape):
        raise ValueError("ONNX Conv 权重不符合规格")
    if weight.data_location == TensorProto.EXTERNAL or weight.external_data or graph.sparse_initializer:
        raise ValueError("ONNX Conv 规格要求单个内嵌权重")
    observed = {attr.name: helper.get_attribute_value(attr) for attr in node.attribute}
    if observed != case.onnx_attributes or len(observed) != len(node.attribute):
        raise ValueError(f"ONNX Conv 参数不符合规格：{observed!r}")
