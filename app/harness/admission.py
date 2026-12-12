"""Infer graph shapes without allocating sampled weights or trusting declared outputs."""
from math import prod

import onnx
from onnx import helper as h


def infer_contract(spec):
    def info(t):
        return h.make_tensor_value_info(t["name"], onnx.TensorProto.DataType.Value(t["dtype"]), t["shape"])

    inputs = [info(t) for t in spec["inputs"]]
    constants = []
    for t in spec["initializers"]:
        value = t.get("values")
        meta = info(t)
        if value is not None and prod(t["shape"]) <= 4096 and t["dtype"] in ("INT64", "INT32"):
            values = value if isinstance(value, list) else [value] * prod(t["shape"])
            if len(values) != prod(t["shape"]):
                raise ValueError(f"{t['name']} 固定值数量与 shape 不符")
            constants.append(h.make_tensor(t["name"], meta.type.tensor_type.elem_type, t["shape"], values))
        else:
            inputs.append(meta)
    nodes = [h.make_node(n["op"], n["inputs"], n["outputs"], **n.get("attrs", {})) for n in spec["nodes"]]
    outputs = [h.make_empty_tensor_value_info(t["name"]) for t in spec["outputs"]]
    graph = h.make_graph(nodes, "admission", inputs, outputs, constants)
    model = h.make_model(graph, opset_imports=[h.make_opsetid("", spec["opset"])])
    inferred = onnx.shape_inference.infer_shapes(model, check_type=True, strict_mode=True)
    for expected, result in zip(spec["outputs"], inferred.graph.output):
        tensor = result.type.tensor_type
        if tensor.elem_type and tensor.elem_type != info(expected).type.tensor_type.elem_type:
            raise ValueError(f"{result.name} 推导类型与声明 {expected['dtype']} 不符")
        if tensor.HasField("shape"):
            shape = [d.dim_value if d.HasField("dim_value") else None for d in tensor.shape.dim]
            if len(shape) != len(expected["shape"]) or any(
                a is not None and a != b for a, b in zip(shape, expected["shape"])
            ):
                hint = "Conv 权重为 [C_out,C_in/group,kH,kW]，输出通道不除以 group" if any(
                    node["op"] == "Conv" for node in spec["nodes"]) else ""
                raise ValueError(f"{result.name} 推导形状 {shape} 与声明 {expected['shape']} 不符。{hint}")
