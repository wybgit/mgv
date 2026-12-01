"""stage: ir_check — DSL 结构深校验。"""

from __future__ import annotations

import json

from ..core.runner import Case, Job, JobManager
from ..dsl.schema import validate_ir, OP_WHITELIST


async def run_ir_check(mgr: JobManager, job: Job, case: Case) -> dict:
    ir = getattr(case, "ir", None)
    if ir is None:
        gdir = mgr.case_dir(job, case) / "generate"
        ir = json.loads((gdir / "ir.json").read_text("utf-8"))
    try:
        validate_ir(ir)
    except Exception as e:  # noqa: BLE001 — 校验失败信息完整传回 LLM
        case.last_error = f"IR 校验失败: {e}"
        raise
    return {"nodes": len(ir["Nodes"]), "ops": [n["Op_Type"] for n in ir["Nodes"]][:12]}
