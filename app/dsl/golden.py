"""golden 推理：ORT CPU（禁优化，保证参考基准纯净）。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import onnxruntime as ort


def run_golden(onnx_path: Path, inputs: dict[str, np.ndarray],
               out_dir: Path) -> dict[str, np.ndarray]:
    so = ort.SessionOptions()
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    sess = ort.InferenceSession(str(onnx_path), so, providers=["CPUExecutionProvider"])
    # Historical artifacts may also contain sampled values for immutable ATC weights.
    initializers = {item.name for item in sess.get_overridable_initializers()}
    results = sess.run(None, {name: value for name, value in inputs.items() if name not in initializers})
    out_names = [o.name for o in sess.get_outputs()]
    out_dir.mkdir(parents=True, exist_ok=True)
    out: dict[str, np.ndarray] = {}
    for name, arr in zip(out_names, results):
        out[name] = arr
        np.save(out_dir / f"{name}.npy", arr)
    return out
