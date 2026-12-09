"""ir2onnx：IR JSON → ONNX 转换（重写自 irjson_model 思路，带 seed 与形状推断）。

关键改进（对比原版 converter.py）：
1. 随机数全走 np.random.default_rng(seed)——golden 输入与 ATC 校准数据一致的前提
2. 逐节点形状推断（前向），矛盾即报错（在转换期暴露而非 ATC 期）
3. 生成输入数据 .npy + 校准 .bin 与模型产物同目录落盘
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper

from .schema import normalize_op

DTYPE_MAP = {
    "float32": (TensorProto.FLOAT, np.float32),
    "float16": (TensorProto.FLOAT16, np.float16),
    "int32": (TensorProto.INT32, np.int32),
    "int64": (TensorProto.INT64, np.int64),
    "uint8": (TensorProto.UINT8, np.uint8),
    "int8": (TensorProto.INT8, np.int8),
    "bool": (TensorProto.BOOL, np.bool_),
}


class ConvertError(Exception):
    pass


def _shape_list(s) -> list[int]:
    if isinstance(s, str):
        return [int(x) for x in s.split(",") if x.strip()]
    return [int(x) for x in s]


def _attrs_to_onnx(attrs: list[dict] | dict | None):
    if isinstance(attrs, dict):
        return dict(attrs)
    out = {}
    for a in attrs or []:
        name, val = a["Name"], a.get("Value")
        t = a.get("Type") or a.get("Data_Type") or ""
        tn = str(t).lower()
        if "int" in tn and not isinstance(val, list):
            out[name] = int(val)
        elif "float" in tn and not isinstance(val, list):
            out[name] = float(val)
        elif isinstance(val, list):
            if val and isinstance(val[0], str):
                out[name] = val  # strings
            elif val and isinstance(val[0], float):
                out[name] = [float(x) for x in val]
            else:
                out[name] = [int(x) for x in val]
        elif isinstance(val, bool):
            out[name] = val
        else:
            out[name] = val
    return out


def _node_attributes(node: dict) -> dict:
    attrs = _attrs_to_onnx(node.get("Attributes"))
    if node["Op_Type"] == "Conv" and "groups" in attrs:
        groups = attrs.pop("groups")
        if "group" in attrs and attrs["group"] != groups:
            raise ConvertError(f"{node['Node_Name']}(Conv): group 和 groups 的值冲突")
        attrs["group"] = groups
    return attrs


# ---------- 形状推断（前向，仅覆盖白名单常见算子） ----------

def _io_names(ir: dict, key: str) -> list[str]:
    """Model_Inputs/Outputs 项兼容字符串或 {Name} 对象。"""
    out = []
    for t in ir[key]:
        out.append(t["Name"] if isinstance(t, dict) else str(t))
    return out


def _infer_shapes(ir: dict) -> dict[str, list[int]]:
    """返回 tensor 名 -> 推断 shape；发现与声明矛盾抛错。"""
    shapes: dict[str, list[int]] = {}
    for name in _io_names(ir, "Model_Inputs"):
        shapes[name] = None  # 待首节点声明
    declared: dict[str, list[int]] = {}
    for node in ir["Nodes"]:
        for t in node["Inputs"] + node["Outputs"]:
            declared[t["Name"]] = _shape_list(t["Shape"])

    def expect(name: str, ctx: str) -> list[int]:
        if name not in declared:
            raise ConvertError(f"{ctx}: 张量 {name!r} 无声明 shape")
        return declared[name]

    for node in ir["Nodes"]:
        op, nn = node["Op_Type"], node["Node_Name"]
        ins = [t["Name"] for t in node["Inputs"]]
        outs = [t["Name"] for t in node["Outputs"]]
        in_shp = [expect(n, nn) for n in ins if n in declared]
        out0 = expect(outs[0], nn) if outs else None
        if op in ("Relu", "Sigmoid", "Tanh", "Softmax", "Dropout", "Identity",
                  "LeakyRelu", "Elu", "Selu", "Abs", "Exp", "Log", "Sqrt",
                  "Floor", "Ceil", "Neg", "BatchNormalization", "Cast", "Pad",
                  "PRelu", "HardSigmoid"):
            if in_shp and out0 is not None and in_shp[0] != out0:
                raise ConvertError(
                    f"{nn}({op}): 输入 {ins[0]} shape {in_shp[0]} 与输出 {outs[0]} {out0} 不一致")
        elif op in ("Add", "Mul", "Sub", "Div", "Min", "Max", "Pow"):
            if len(in_shp) >= 2 and in_shp[0] != in_shp[1]:
                # 逐元素算子允许广播，但至少维度要兼容
                a, b = in_shp[0], in_shp[1]
                if len(a) != len(b):
                    raise ConvertError(
                        f"{nn}({op}): 输入维度不一致 {a} vs {b}（本工具不支持隐式广播改写）")
        elif op == "Conv":
            if len(in_shp) >= 2:
                x, w = in_shp[0], in_shp[1]
                if len(x) != 4:
                    raise ConvertError(f"{nn}(Conv): 输入须 NCHW 4 维，得到 {x}")
                if len(w) != 4:
                    raise ConvertError(f"{nn}(Conv): 权重须 OIHW 4 维，得到 {w}")
                attrs = _node_attributes(node)
                group = attrs.get("group", 1)
                if not isinstance(group, int) or group <= 0 or x[1] != w[1] * group or w[0] % group:
                    raise ConvertError(
                        f"{nn}(Conv): 输入通道 {x[1]}、权重形状 {w} 与 group={group} 不匹配")
                k = attrs.get("kernel_shape") or w[2:4]
                if w[2] != k[0] or w[3] != k[1]:
                    raise ConvertError(f"{nn}(Conv): kernel_shape {k} 与权重 {w[2:4]} 不符")
                pads = attrs.get("pads", [0, 0, 0, 0])
                strides = attrs.get("strides", [1, 1])
                dil = attrs.get("dilations", [1, 1])
                h = (x[2] + pads[0] + pads[2] - dil[0] * (k[0] - 1) - 1) // strides[0] + 1
                w_ = (x[3] + pads[1] + pads[3] - dil[1] * (k[1] - 1) - 1) // strides[1] + 1
                exp = [x[0], w[0], h, w_]
                if out0 is not None and out0 != exp:
                    raise ConvertError(
                        f"{nn}(Conv): 推断输出 {exp} 与声明 {out0} 不一致")
        elif op in ("MaxPool", "AveragePool"):
            if in_shp:
                x = in_shp[0]
                attrs = _attrs_to_onnx(node.get("Attributes"))
                k = attrs.get("kernel_shape")
                strides = attrs.get("strides", [1, 1])
                pads = attrs.get("pads", [0, 0, 0, 0])
                if not k:
                    raise ConvertError(f"{nn}({op}): 缺 kernel_shape")
                h = (x[2] + pads[0] + pads[2] - k[0]) // strides[0] + 1
                w_ = (x[3] + pads[1] + pads[3] - k[1]) // strides[1] + 1
                exp = [x[0], x[1], h, w_]
                if out0 is not None and out0 != exp:
                    raise ConvertError(
                        f"{nn}({op}): 推断输出 {exp} 与声明 {out0} 不一致")
        elif op == "MatMul":
            if len(in_shp) >= 2:
                a, b = in_shp[0], in_shp[1]
                if a[-1] != b[-2]:
                    raise ConvertError(
                        f"{nn}(MatMul): 内积维不符 {a} x {b}")
                exp = a[:-1] + [b[-1]]
                if out0 is not None and out0 != exp:
                    raise ConvertError(f"{nn}(MatMul): 推断输出 {exp} 与声明 {out0} 不一致")
        elif op == "Gemm":
            if len(in_shp) >= 2:
                a, b = in_shp[0], in_shp[1]
                exp = [a[0], b[1] if len(b) == 2 else b[0]]
                if out0 is not None and out0 != exp:
                    raise ConvertError(f"{nn}(Gemm): 推断输出 {exp} 与声明 {out0} 不一致")
        elif op == "Reshape":
            pass  # 由声明决定，ORT 期校验
        elif op in ("Concat",):
            axis = _attrs_to_onnx(node.get("Attributes")).get("axis", 1)
            total = sum(s[axis] for s in in_shp if s)
            base = list(in_shp[0])
            exp = base[:axis] + [total] + base[axis + 1:]
            if out0 is not None and out0 != exp:
                raise ConvertError(f"{nn}(Concat): 推断输出 {exp} 与声明 {out0} 不一致")
    return declared


# ---------- 权重 materialize ----------

def _materialize(node: dict, rng: np.random.Generator) -> list[onnx.TensorProto]:
    """Offline 输入 → initializer。Data_Value 精确 / Data_Range 随机（rng 种子控制）。"""
    inits = []
    for t in node["Inputs"]:
        if t.get("Data_Format") != "Offline":
            continue
        name, shape = t["Name"], _shape_list(t["Shape"])
        dtype = t.get("Data_Type", "float32")
        if dtype not in DTYPE_MAP:
            raise ConvertError(f"{name}: dtype {dtype} 不可 materialize")
        _, np_dtype = DTYPE_MAP[dtype]
        size = int(np.prod(shape)) if shape else 1
        if "Data_Value" in t and t["Data_Value"] is not None:
            v = t["Data_Value"]
            if isinstance(v, list):
                if len(v) != size:
                    v = (list(v) * ((size // len(v)) + 1))[:size]  # 广播填充
                arr = np.asarray(v, dtype=np_dtype).reshape(shape)
            else:
                arr = np.full(shape, v, dtype=np_dtype)
        else:
            lo, hi = t.get("Data_Range", [-0.1, 0.1])
            if np.issubdtype(np_dtype, np.integer):
                arr = rng.integers(int(lo), int(max(lo + 1, hi)), size=shape).astype(np_dtype)
            else:
                arr = rng.uniform(float(lo), float(hi), size=shape).astype(np_dtype)
        inits.append(numpy_helper.from_array(arr, name))
    return inits


def build_onnx(ir: dict, seed: int = 0) -> tuple[onnx.ModelProto, dict]:
    """IR → (ModelProto, 输入采样)。seed 同时控制权重与输入数据。"""
    rng = np.random.default_rng(seed)
    inits: list[onnx.TensorProto] = []
    nodes: list[onnx.NodeProto] = []
    for node in ir["Nodes"]:
        inits.extend(_materialize(node, rng))
        ins = [t["Name"] for t in node["Inputs"]]
        outs = [t["Name"] for t in node["Outputs"]]
        nodes.append(helper.make_node(
            node["Op_Type"], ins, outs, name=node["Node_Name"],
            **_node_attributes(node)))
    _infer_shapes(ir)  # 抛 ConvertError

    initializer_names = {item.name for item in inits}
    graph_inputs = [
        helper.make_tensor_value_info(
            n, DTYPE_MAP[t["Data_Type"]][0], _shape_list(t["Shape"]))
        for n in _io_names(ir, "Model_Inputs")
        if n not in initializer_names
        for t in [next(x for nd in ir["Nodes"] for x in nd["Inputs"] if x["Name"] == n)]
    ]
    graph_outputs = [
        helper.make_tensor_value_info(
            n, DTYPE_MAP[t["Data_Type"]][0], _shape_list(t["Shape"]))
        for n in _io_names(ir, "Model_Outputs")
        for t in [next(x for nd in ir["Nodes"] for x in nd["Outputs"] if x["Name"] == n)]
    ]
    graph = helper.make_graph(nodes, ir.get("Case_Name", "model"),
                               graph_inputs, graph_outputs, initializer=inits)
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", ir["Opset"])])
    model.ir_version = min(model.ir_version, 8)
    onnx.checker.check_model(model)
    return model, {}


def sample_inputs(ir: dict, seed: int = 0) -> dict[str, np.ndarray]:
    """按模型输入声明的 Data_Range/类型采样输入（与 ATC 校准数据同源）。"""
    rng = np.random.default_rng(seed + 1000)
    out: dict[str, np.ndarray] = {}
    for n in _io_names(ir, "Model_Inputs"):
        t = next(x for nd in ir["Nodes"] for x in nd["Inputs"] if x["Name"] == n)
        if t.get("Data_Format") == "Offline":
            continue
        shape = _shape_list(t["Shape"])
        _, np_dtype = DTYPE_MAP[t["Data_Type"]]
        if "Data_Value" in t and t["Data_Value"] is not None:
            v = t["Data_Value"]
            arr = (np.asarray(v, dtype=np_dtype).reshape(shape)
                   if isinstance(v, list) and np.asarray(v).size == int(np.prod(shape))
                   else np.full(shape, v, dtype=np_dtype))
        else:
            lo, hi = t.get("Data_Range", [0.0, 1.0])
            if np.issubdtype(np_dtype, np.integer):
                arr = rng.integers(int(lo), int(max(lo + 1, hi)), size=shape).astype(np_dtype)
            else:
                arr = rng.uniform(float(lo), float(hi), size=shape).astype(np_dtype)
        out[n] = arr
    return out


def convert(ir: dict, out_dir: Path, seed: int = 0) -> Path:
    """完整转换：model.onnx + input/*.npy + calib.bin 落盘，返回 onnx 路径。"""
    model, _ = build_onnx(ir, seed=seed)
    onnx_path = out_dir / "model.onnx"
    onnx.save(model, str(onnx_path))
    (out_dir / "input").mkdir(parents=True, exist_ok=True)
    inputs = sample_inputs(ir, seed=seed)
    for name, arr in inputs.items():
        np.save(out_dir / "input" / f"{name}.npy", arr)
        arr.astype(np.float32).tofile(out_dir / "input" / f"{name}.bin")
    (out_dir / "ir.json").write_text(json.dumps(ir, ensure_ascii=False, indent=2), "utf-8")
    return onnx_path
