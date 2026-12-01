"""stage: golden — ORT 参考推理。"""

from __future__ import annotations

import numpy as np

from ..core.runner import Case, Job, JobManager
from ..dsl.golden import run_golden


async def run_golden_stage(mgr: JobManager, job: Job, case: Case) -> dict:
    cdir = mgr.case_dir(job, case)
    odir = cdir / "onnx_build"
    input_dir = odir / "input"
    inputs = {path.stem: np.load(path, allow_pickle=False) for path in input_dir.glob("*.npy")}
    if not inputs:
        raise FileNotFoundError("ONNX 阶段保存的参考输入不存在，请从头执行用例")
    gdir = cdir / "golden"
    outputs = run_golden(odir / "model.onnx", inputs, gdir)
    first = next(iter(outputs.values()))
    return {"outputs": len(outputs),
            "first_shape": list(first.shape),
            "first_absmax": float(np.abs(first).max()) if first.size else 0.0}
