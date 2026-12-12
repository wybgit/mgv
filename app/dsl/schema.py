"""IR JSON DSL 校验：结构深校验 + 算子白名单（LLM 生成物的第一道门）。"""

from __future__ import annotations

import re

# opset13 下 ATC(mindcmd) 常用且 ORT 可推理的算子白名单。
# 大小写容错：relu/ReLU/Relu 均接受，写入 ONNX 时规范化。
OP_WHITELIST = {
    "Conv", "Relu", "BatchNormalization", "Add", "Mul", "Concat", "Split",
    "MatMul", "Gemm", "MaxPool", "AveragePool", "GlobalAveragePool",
    "Reshape", "Flatten", "Transpose", "Squeeze", "Unsqueeze", "Identity",
    "LeakyRelu", "Sigmoid", "Tanh", "Softmax", "Dropout", "Pad", "Slice",
    "ReduceMean", "ReduceSum", "ReduceMax", "ReduceMin", "Clip", "Abs",
    "Sub", "Div", "Exp", "Log", "Sqrt", "Floor", "Ceil", "Neg", "Pow",
    "Min", "Max", "Mean", "HardSigmoid", "Elu", "Selu", "PRelu",
    "Gather", "GatherElements", "Cast", "Shape", "ConstantOfShape",
    "Expand", "Tile", "Where", "Equal", "Greater", "Less", "Not", "And", "Or",
    "ArgMax", "ArgMin", "TopK", "LSTM", "Resize",
}

# 算子别名/拼写容错映射（不规范写法 → 规范写法）
OP_ALIASES = {
    "relu": "Relu", "relu6": "Relu", "conv": "Conv", "convolution": "Conv",
    "conv2d": "Conv", "batchnorm": "BatchNormalization",
    "batchnormlization": "BatchNormalization", "batch_normalization": "BatchNormalization",
    "bn": "BatchNormalization", "matmul": "MatMul", "gemm": "Gemm",
    "linear": "Gemm", "dense": "Gemm", "fc": "Gemm", "maxpool": "MaxPool",
    "maxpool2d": "MaxPool", "avgpool": "AveragePool", "averagepooling": "AveragePool",
    "globalavgpool": "GlobalAveragePool", "global_average_pool": "GlobalAveragePool",
    "add": "Add", "sum": "Add", "mul": "Mul", "multiply": "Mul",
    "sub": "Sub", "subtract": "Sub", "div": "Div", "divide": "Div",
    "concat": "Concat", "concatenate": "Concat", "split": "Split",
    "reshape": "Reshape", "flatten": "Flatten", "transpose": "Transpose",
    "squeeze": "Squeeze", "unsqueeze": "Unsqueeze", "identity": "Identity",
    "leakyrelu": "LeakyRelu", "leaky_relu": "LeakyRelu",
    "sigmoid": "Sigmoid", "tanh": "Tanh", "softmax": "Softmax",
    "dropout": "Dropout", "pad": "Pad", "slice": "Slice",
    "reducemean": "ReduceMean", "reducesum": "ReduceSum",
    "clip": "Clip", "abs": "Abs", "exp": "Exp", "log": "Log", "sqrt": "Sqrt",
    "floor": "Floor", "ceil": "Ceil", "neg": "Neg", "pow": "Pow",
    "min": "Min", "max": "Max", "mean": "Mean", "elu": "Elu", "selu": "Selu",
    "prelu": "PRelu", "p_relu": "PRelu", "gather": "Gather",
    "gatherelements": "GatherElements", "gather_elements": "GatherElements",
    "cast": "Cast", "shape": "Shape", "constantofshape": "ConstantOfShape",
    "expand": "Expand", "tile": "Tile", "where": "Where",
    "equal": "Equal", "greater": "Greater", "less": "Less", "not": "Not",
    "and": "And", "or": "Or", "argmax": "ArgMax", "argmin": "ArgMin",
    "topk": "TopK", "lstm": "LSTM", "resize": "Resize",
}


def normalize_op(name: str) -> str | None:
    """返回规范算子名；不在白名单返回 None。"""
    if not name:
        return None
    if name in OP_WHITELIST:
        return name
    low = name.lower()
    if low in OP_ALIASES:
        return OP_ALIASES[low]
    if low.capitalize() in OP_WHITELIST:  # sigmoid → Sigmoid
        return low.capitalize()
    return None


class IRCheckError(Exception):
    pass


_SHAPE_RE = re.compile(r"^\s*\d+(\s*,\s*\d+)*\s*$")


def _check_shape(v: str, ctx: str):
    if not isinstance(v, str) or not _SHAPE_RE.match(v):
        raise IRCheckError(f"{ctx}: shape 必须是逗号分隔的整数串，得到 {v!r}")


def _check_dtype(v: str, ctx: str):
    ok = {"float32", "float16", "int32", "int64", "uint8", "int8", "bool"}
    if v not in ok:
        raise IRCheckError(f"{ctx}: Data_Type {v!r} 不支持（{sorted(ok)}）")


def validate_ir(ir: dict) -> dict:
    """结构深校验。通过返回规范化后的 IR（写入前就地容错），失败抛 IRCheckError。"""
    for k in ("Case_Name", "Case_Purpose", "Opset", "Model_Inputs", "Model_Outputs", "Nodes"):
        if k not in ir:
            raise IRCheckError(f"缺少必需字段 {k}")
    if not isinstance(ir["Nodes"], list) or not ir["Nodes"]:
        raise IRCheckError("Nodes 必须是非空列表")
    if not isinstance(ir["Model_Inputs"], list) or not ir["Model_Inputs"]:
        raise IRCheckError("Model_Inputs 必须是非空列表")
    if not isinstance(ir["Model_Outputs"], list) or not ir["Model_Outputs"]:
        raise IRCheckError("Model_Outputs 必须是非空列表")
    opset = ir["Opset"]
    if not isinstance(opset, int) or not (7 <= opset <= 17):
        raise IRCheckError(f"Opset={opset} 越界（7~17）")
    # Model_Inputs/Outputs 兼容两种 LLM 输出形式：字符串名列表（旧示例）或
    # 含 Name 的对象列表；统一规范化为对象形式，缺失的 Shape/DataType
    # 由节点声明补充（下游 ir2onnx 按节点 Inputs 解析）。
    declared_by_name: dict[str, dict] = {}
    for node in ir["Nodes"]:
        for t in node.get("Inputs", []) + node.get("Outputs", []):
            if isinstance(t, dict) and "Name" in t and t["Name"] not in declared_by_name:
                declared_by_name[t["Name"]] = t
    for key in ("Model_Inputs", "Model_Outputs"):
        norm: list[dict] = []
        for j, t in enumerate(ir[key]):
            if isinstance(t, str):
                t = {"Name": t}
            tctx = f"{key}[{j}]"
            if not isinstance(t, dict) or "Name" not in t:
                raise IRCheckError(f"{tctx}: 必须是含 Name 的对象或张量名字符串，得到 {t!r}")
            name = t["Name"]
            if not isinstance(name, str) or not name or name in {".", ".."} or any(ch in name for ch in "/\\\0"):
                raise IRCheckError(f"{tctx}: 模型输入输出名称不可包含路径字符")
            ref = declared_by_name.get(t["Name"], {})
            merged = {**ref, **t}  # 显式声明优先，缺项回退节点声明
            _check_shape(merged.get("Shape"), f"{tctx}.Shape")
            _check_dtype(merged.get("Data_Type"), f"{tctx}.Data_Type")
            norm.append(merged)
        ir[key] = norm

    seen_outputs: dict[str, str] = {}  # tensor 名 -> producer 节点
    tensor_contracts = {}
    node_names: set[str] = set()
    unknown_ops: list[str] = []

    for i, node in enumerate(ir["Nodes"]):
        ctx = f"Nodes[{i}]"
        for k in ("Node_Name", "Op_Type", "Inputs", "Outputs"):
            if k not in node:
                raise IRCheckError(f"{ctx} 缺少 {k}")
        nn = node["Node_Name"]
        if nn in node_names:
            raise IRCheckError(f"{ctx}: Node_Name {nn!r} 重复")
        node_names.add(nn)

        op = normalize_op(node["Op_Type"])
        if op is None:
            unknown_ops.append(f"{nn}:{node['Op_Type']}")
            continue  # 收集全部再报
        node["Op_Type"] = op  # 规范化写回

        if not isinstance(node["Inputs"], list) or not node["Inputs"]:
            raise IRCheckError(f"{ctx}: Inputs 必须是非空列表")
        if not isinstance(node["Outputs"], list) or not node["Outputs"]:
            raise IRCheckError(f"{ctx}: Outputs 必须是非空列表")
        for j, t in enumerate(node["Inputs"]):
            tctx = f"{ctx}.Inputs[{j}]"
            if "Name" not in t or "Shape" not in t or "Data_Type" not in t:
                raise IRCheckError(f"{tctx} 缺少 Name/Shape/Data_Type")
            _check_shape(t["Shape"], tctx)
            _check_dtype(t["Data_Type"], tctx)
            fmt = t.get("Data_Format", "Online")
            if fmt not in ("Online", "Offline"):
                raise IRCheckError(f"{tctx}: Data_Format 必须是 Online|Offline，得到 {fmt!r}")
            rng = t.get("Data_Range")
            if rng is not None:
                if (not isinstance(rng, (list, tuple)) or len(rng) != 2
                        or rng[0] > rng[1]):
                    raise IRCheckError(f"{tctx}: Data_Range 必须是 [min, max] 且 min<=max")
        for j, t in enumerate(node["Outputs"]):
            octx = f"{ctx}.Outputs[{j}]"
            if "Name" not in t or "Shape" not in t or "Data_Type" not in t:
                raise IRCheckError(f"{octx} 缺少 Name/Shape/Data_Type")
            _check_shape(t["Shape"], octx)
            _check_dtype(t["Data_Type"], octx)
            on = t["Name"]
            if on in seen_outputs:
                raise IRCheckError(
                    f"{octx}: 输出 {on!r} 已由 {seen_outputs[on]} 产出（张量名冲突）")
            seen_outputs[on] = nn
        for tensor in node["Inputs"] + node["Outputs"]:
            name = tensor["Name"]
            signature = (tuple(int(dim) for dim in tensor["Shape"].split(",")), tensor["Data_Type"])
            if tensor_contracts.setdefault(name, signature) != signature:
                raise IRCheckError(f"{nn}: 张量 {name!r} 在各节点的形状或类型不一致")

    if unknown_ops:
        raise IRCheckError("非白名单算子: " + "; ".join(unknown_ops))

    # 图连通性：模型输入集合、悬空输入检查
    def _names(items):
        out = []
        for it in items:
            if isinstance(it, dict):
                if "Name" not in it:
                    raise IRCheckError(f"输入/输出项缺少 Name: {it!r}")
                out.append(it["Name"])
            else:
                out.append(str(it))
        return set(out)

    model_inputs = _names(ir["Model_Inputs"])
    available = model_inputs | _collect_offline_names(ir)
    for i, node in enumerate(ir["Nodes"]):
        for j, t in enumerate(node["Inputs"]):
            name = t["Name"]
            if name in available:
                continue
            if name in seen_outputs:
                raise IRCheckError(f"Nodes[{i}].Inputs[{j}]: 张量 {name!r} 必须先由上游节点产出")
            raise IRCheckError(
                f"Nodes[{i}].Inputs[{j}]: {name!r} 既非模型输入也非任何节点输出")
        available.update(tensor["Name"] for tensor in node["Outputs"])
    for o in _names(ir["Model_Outputs"]):
        if o not in seen_outputs:
            raise IRCheckError(f"Model_Outputs 中的 {o!r} 无产出节点")

    return ir


def _collect_offline_names(ir: dict) -> set[str]:
    names = set()
    for node in ir["Nodes"]:
        for t in node.get("Inputs", []):
            if t.get("Data_Format") == "Offline":
                names.add(t.get("Name"))
    return names
