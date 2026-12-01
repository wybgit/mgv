"""stage: onnx_build — IR JSON → ONNX + 输入采样落盘。"""

from __future__ import annotations

import hashlib
import json

from ..core.runner import Case, Job, JobManager
from ..dsl import ir2onnx


async def run_onnx_build(mgr: JobManager, job: Job, case: Case) -> dict:
    ir = getattr(case, "ir", None)
    if ir is None:
        gdir = mgr.case_dir(job, case) / "generate"
        ir = json.loads((gdir / "ir.json").read_text("utf-8"))
    odir = mgr.case_dir(job, case) / "onnx_build"
    odir.mkdir(parents=True, exist_ok=True)
    seed = int.from_bytes(hashlib.sha256(case.case_id.encode()).digest()[:4], "big")
    try:
        onnx_path = ir2onnx.convert(ir, odir, seed=seed)
    except Exception as e:  # noqa: BLE001
        case.last_error = f"ONNX 转换失败: {e}"
        raise
    return {"onnx": onnx_path.name,
            "size_kb": round(onnx_path.stat().st_size / 1024, 1),
            "seed": seed}
