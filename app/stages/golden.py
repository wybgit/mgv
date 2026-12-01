"""stage: golden — ORT 参考推理。"""

from __future__ import annotations

import json

import numpy as np

from ..core.runner import Case, Job, JobManager
from ..dsl import ir2onnx
from ..dsl.golden import run_golden


async def run_golden_stage(mgr: JobManager, job: Job, case: Case) -> dict:
    cdir = mgr.case_dir(job, case)
    odir = cdir / "onnx_build"
    seed = 20261130 + hash(case.case_id) % 100000
    ir = getattr(case, "ir", None)
    if ir is None:
        ir = json.loads((odir.parent / "generate" / "ir.json").read_text("utf-8"))
    inputs = ir2onnx.sample_inputs(ir, seed=seed)
    # 输入与 onnx_build 阶段采样保持同 seed 同数据
    gdir = cdir / "golden"
    outputs = run_golden(odir / "model.onnx", inputs, gdir)
    first = next(iter(outputs.values()))
    return {"outputs": len(outputs),
            "first_shape": list(first.shape),
            "first_absmax": float(np.abs(first).max()) if first.size else 0.0}
