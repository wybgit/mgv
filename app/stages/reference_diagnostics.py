"""Verify common reference-side causes without relying on the attribution model."""

import numpy as np
import onnx
import onnxruntime as ort

REPLAY_OPERATORS = {"Conv", "Gemm", "MatMul", "Add", "Sub", "Mul", "Relu", "Identity", "Transpose"}


def zero_tolerance_findings(report):
    for name, result in (report.get("tensors") or {}).items():
        atol, rtol = result.get("atol"), result.get("rtol")
        cosine, minimum = result.get("cosine"), result.get("threshold")
        if (result.get("reason") == "elementwise_tolerance" and (atol == 0 or rtol == 0)
                and (atol or 0) == (rtol or 0) == 0
                and cosine is not None and minimum is not None and cosine >= minimum):
            yield {
                "code": "exact_tolerance",
                "message": f"{name} 的余弦 {cosine} 已通过门限 {minimum}。逐元素规则要求误差为 0，"
                           f"实际最大绝对误差 {result.get('max_abs')}，超限元素 {result.get('values_over_tolerance')} 个。",
            }


def initializer_finding(model: bytes, load_array, names: list[str]):
    graph = onnx.load_model_from_string(model).graph
    constants = {item.name for item in graph.initializer}
    constants.update(item.values.name for item in graph.sparse_initializer)
    declared = {item.name for item in graph.input}
    sampled = {name: load_array(f"onnx_build/input/{name}.npy") for name in sorted(declared & constants)[:8]}
    sampled = {name: value for name, value in sampled.items() if value is not None}
    if not sampled:
        return None
    finding = {
        "code": "initializer_override_possible",
        "message": f"历史 ONNX 同时将 {'、'.join(sampled)} 声明为输入和初始化权重，且保存了相应的采样文件。",
    }
    if (not names or not 1 <= len(graph.node) <= 16 or len(graph.input) > 8
            or any(node.domain not in ("", "ai.onnx") or node.op_type not in REPLAY_OPERATORS for node in graph.node)):
        return finding
    golden_outputs = [(name, load_array(f"golden/{name}.npy")) for name in names[:3] if name]
    if not golden_outputs or any(value is None for _, value in golden_outputs):
        return finding
    try:
        settings = ort.SessionOptions()
        settings.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
        settings.intra_op_num_threads = 1
        settings.inter_op_num_threads = 1
        session = ort.InferenceSession(model, settings, providers=["CPUExecutionProvider"])
        feeds = {item.name: load_array(f"onnx_build/input/{item.name}.npy") for item in session.get_inputs()}
        if any(value is None for value in feeds.values()):
            return finding
        keys = [name for name, _ in golden_outputs]
        with_override = session.run(keys, {**feeds, **sampled})
        fixed_weights = session.run(keys, feeds)
    except Exception:  # Optional historical replay; preserve the observed metadata if ORT cannot run it.
        return finding
    confirmed = [name for (name, old), modified, fixed in zip(golden_outputs, with_override, fixed_weights)
                 if np.array_equal(old, modified) and not np.array_equal(old, fixed)]
    if confirmed:
        finding["code"] = "initializer_override_confirmed"
        finding["message"] += f" 独立 A/B 推理确认：覆盖这些权重时精确重现历史 Golden（{'、'.join(confirmed)}），"
        finding["message"] += "仅使用 ONNX 内置权重时结果发生变化。历史 Golden 使用了采样权重。"
    return finding
