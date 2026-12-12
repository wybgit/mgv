"""stage: onnx_build — IR JSON → ONNX + 输入采样落盘。"""

from __future__ import annotations

import asyncio
import hashlib
import json

from ..core.runner import Case, Job, JobManager
from ..config import write_json
from ..case_evidence import fingerprints
from ..dsl import ir2onnx
from ..dsl.contract import inspect_model, verify_contract


class ContractMismatch(ValueError):
    def __init__(self, report):
        self.stage_summary = {"contract_check": report}
        fields = "、".join(item["field"] for item in report["differences"][:8])
        super().__init__("模型与计划规格不一致：" + fields)


class ReproductionMismatch(ValueError):
    def __init__(self, check):
        self.stage_summary = {"contract_check": check, "archive_check": {"status": "mismatch"}}
        super().__init__("重建的 ONNX 或输入与归档指纹不一致")


async def run_onnx_build(mgr: JobManager, job: Job, case: Case) -> dict:
    if source := job.options.get("model_source"):
        from ..harness.seeds import copy_reproduction

        evidence = await asyncio.to_thread(copy_reproduction,
            mgr.job_dir(job.job_id) / "model-source", mgr.case_dir(job, case) / "onnx_build")
        if any(evidence[key] != source[key] for key in ("model_sha256", "input_sha256")):
            raise ValueError("原样模型或输入指纹已变化")
        return {"onnx": "model.onnx", "model_sha256": evidence["model_sha256"], "source": "model",
                "contract_check": {"status": "verified_source"}}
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
    if case.archive_seed is not None:
        seed = case.archive_seed
    try:
        onnx_path = ir2onnx.convert(ir, odir, seed=seed)
        observed, initializers, coverage = inspect_model(onnx_path, ir)
        check = {"status": "unavailable"}
        if spec is not None:
            validate_onnx(spec, onnx_path)
            check = {"status": "matched", "source": "harness"}
        elif case.contract:
            differences = verify_contract(case.contract, observed, initializers, odir / "input")
            check = {"status": "mismatch" if differences else "matched", "source": "plan",
                     "differences": differences[:24]}
        write_json(odir / "contract.json", {"result": check, "planned": case.contract, "observed": observed})
        if check["status"] == "mismatch":
            raise ContractMismatch(check)
        archive_check = {}
        if case.archive_seed is not None and (expected := case.archive_execution or {}).get("model_sha256"):
            actual = fingerprints(odir)
            if any(expected.get(key) != value for key, value in actual.items()):
                raise ReproductionMismatch(check)
            archive_check = {"archive_check": {"status": "matched"}}
    except Exception as e:  # noqa: BLE001
        case.last_error = f"ONNX 转换失败: {e}"
        raise
    return {"onnx": onnx_path.name,
            "size_kb": round(onnx_path.stat().st_size / 1024, 1),
            "seed": seed, "contract_check": check, "coverage": coverage, **archive_check}
