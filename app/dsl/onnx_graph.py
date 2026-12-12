"""Compact ONNX graph metadata for the viewer and retained evidence."""

from pathlib import Path

ONNX_GRAPH_MAX_NODES = 200
ONNX_GRAPH_SNAPSHOT = "onnx-graph.json"


def onnx_graph_ir(path: Path) -> dict | None:
    import onnx

    model = onnx.load(path, load_external_data=False)
    if len(model.graph.node) > ONNX_GRAPH_MAX_NODES:
        return None
    try:
        model = onnx.shape_inference.infer_shapes(model)
    except (ValueError, RuntimeError, onnx.shape_inference.InferenceError):
        pass
    graph = model.graph
    shapes = {}
    for value in [*graph.input, *graph.output, *graph.value_info]:
        tensor = value.type.tensor_type
        if tensor.HasField("shape"):
            shapes[value.name] = ",".join(
                str(d.dim_value) if d.HasField("dim_value") else d.dim_param or "?"
                for d in tensor.shape.dim) or "scalar"
    initializers = {item.name for item in graph.initializer}
    for item in graph.initializer:
        shapes[item.name] = ",".join(map(str, item.dims)) or "scalar"
    for item in graph.sparse_initializer:
        initializers.add(item.values.name)
        shapes[item.values.name] = ",".join(map(str, item.dims)) or "scalar"

    def tensor(name):
        return {"Name": name, "Shape": shapes.get(name, "?")}

    return {
        "Model_Inputs": [tensor(item.name) for item in graph.input if item.name not in initializers],
        "Model_Outputs": [tensor(item.name) for item in graph.output],
        "Nodes": [{"Node_Name": f"{node.name or node.op_type} #{index + 1}", "Op_Type": node.op_type,
                   "Inputs": [tensor(name) for name in node.input if name],
                   "Outputs": [tensor(name) for name in node.output if name]}
                  for index, node in enumerate(graph.node)],
    }
