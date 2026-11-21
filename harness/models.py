"""Reference runtime and data generation; model codec lives in dsl.py."""
import json
import numpy as np
import onnx
import onnxruntime as ort
from onnx import TensorProto, helper, numpy_helper
from .dsl import IR_GUIDE, build, sample, from_model


def session(path):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    return ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])


def prepare_inputs(path, folder, seed=42, ir=None):
    """No ORT dependency on the ATC-only path. Preserve graph input order."""
    model = onnx.load(str(path))
    rng = np.random.default_rng(seed)
    declarations = {x["Name"]: x for node in (ir or {}).get("Nodes", []) for x in node.get("Inputs", []) if isinstance(x, dict)}
    manifest = []
    feed = {}
    initializers = {x.name for x in model.graph.initializer}
    for graph_input in model.graph.input:
        if graph_input.name in initializers:
            continue
        tensor = graph_input.type.tensor_type
        if not graph_input.type.HasField("tensor_type") or any(not d.HasField("dim_value") or d.dim_value < 1 for d in tensor.shape.dim):
            raise ValueError("首版仅支持静态 shape")
        shape = [d.dim_value for d in tensor.shape.dim]
        if int(np.prod(shape, dtype=object)) > 2_000_000:
            raise ValueError("输入元素超限")
        info = dict(declarations.get(graph_input.name, {}))
        info.update(Name=graph_input.name, Shape=shape, Data_Type=tensor.elem_type)
        feed[graph_input.name] = sample(info, rng)
        # Safe filenames do not depend on tensor names, which can contain slashes.
        index = len(manifest)
        filename = f"input-{index}.bin"
        feed[graph_input.name].tofile(folder / filename)
        manifest.append({"name": graph_input.name, "shape": shape, "dtype": str(feed[graph_input.name].dtype), "file": filename})
    np.savez(folder / "inputs.npz", **feed)
    (folder / "input-manifest.json").write_text(json.dumps({"seed": seed, "inputs": manifest}, ensure_ascii=False, indent=2), encoding="utf-8")
    return feed


def golden(path, folder, seed=42, ir=None):
    sess = session(path)
    feed = prepare_inputs(path, folder, seed=seed, ir=ir)
    results = dict(zip([x.name for x in sess.get_outputs()], sess.run(None, feed)))
    if any(not np.isfinite(v).all() for v in results.values()):
        raise ValueError("参考输出包含 NaN/Inf")
    np.savez(folder / "golden.npz", **results)
    return feed, results


def summary(path):
    model = onnx.load(path, load_external_data=False)
    if any(t.data_location == TensorProto.EXTERNAL for t in model.graph.initializer):
        raise ValueError("首版不接收带外部权重文件的 ONNX")
    onnx.checker.check_model(model)
    return {"nodes": [{"op": n.op_type, "domain": n.domain, "inputs": list(n.input), "outputs": list(n.output), "attributes": str(n.attribute)[:2000]} for n in model.graph.node], "inputs": [str(x) for x in model.graph.input], "outputs": [str(x) for x in model.graph.output]}


def demo_ir(rule):
    shape = [1, 3, 8, 8] if rule != "shape" else [1, 3, 1, 1]
    nodes = [{"Node_Name": "relu1", "Op_Type": "Relu", "Inputs": [{"Name": "x", "Shape": shape, "Data_Type": "float32", "Data_Format": "Online", "Data_Range": [-1, 1]}], "Outputs": [{"Name": "y", "Shape": shape, "Data_Type": "float32"}], "Attributes": []}]
    if rule == "cascade":
        nodes.append({"Node_Name": "sigmoid1", "Op_Type": "Sigmoid", "Inputs": [{"Name": "y", "Shape": shape, "Data_Type": "float32", "Data_Format": "Online"}], "Outputs": [{"Name": "z", "Shape": shape, "Data_Type": "float32"}], "Attributes": []})
    return {"Case_Name": "Demo_" + rule, "Case_Purpose": "固定演示结构", "Opset": 13, "Model_Inputs": ["x"], "Model_Outputs": [nodes[-1]["Outputs"][0]["Name"]], "Nodes": nodes}
