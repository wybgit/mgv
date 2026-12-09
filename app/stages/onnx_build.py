"""stage: onnx_build — IR JSON → ONNX + 输入采样落盘。"""

from __future__ import annotations

import asyncio
import hashlib
import json

from ..core.runner import Case, Job, JobManager
from ..dsl import ir2onnx


async def run_onnx_build(mgr: JobManager, job: Job, case: Case) -> dict:
    if source := job.options.get("model_source"):
        from ..harness.seeds import copy_reproduction

        evidence = await asyncio.to_thread(copy_reproduction,
            mgr.job_dir(job.job_id) / "model-source", mgr.case_dir(job, case) / "onnx_build")
        if any(evidence[key] != source[key] for key in ("model_sha256", "input_sha256")):
            raise ValueError("原样模型或输入指纹已变化")
        return {"onnx": "model.onnx", "model_sha256": evidence["model_sha256"], "source": "model"}
    ir = getattr(case, "ir", None)
    if ir is None:
        gdir = mgr.case_dir(job, case) / "generate"
        ir = json.loads((gdir / "ir.json").read_text("utf-8"))
    odir = mgr.case_dir(job, case) / "onnx_build"
    odir.mkdir(parents=True, exist_ok=True)
    seed_key = case.case_id
    spec = None
    if case.harness_spec is not None:
        from ..harness.spec import ConvCase, validate_onnx

        spec = ConvCase(**case.harness_spec)
        seed_key = spec.key
    seed = int.from_bytes(hashlib.sha256(seed_key.encode()).digest()[:4], "big")
    try:
        onnx_path = ir2onnx.convert(ir, odir, seed=seed)
        if spec is not None:
            validate_onnx(spec, onnx_path)
    except Exception as e:  # noqa: BLE001
        case.last_error = f"ONNX 转换失败: {e}"
        raise
    return {"onnx": onnx_path.name,
            "size_kb": round(onnx_path.stat().st_size / 1024, 1),
            "seed": seed}
