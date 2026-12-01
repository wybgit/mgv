"""stage: compare — ORT golden vs NPU 仿真输出精度比对。"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from ..compare import compare_arrays
from ..core.runner import Case, Job, JobManager


async def run_compare(mgr: JobManager, job: Job, case: Case) -> dict:
    cdir = mgr.case_dir(job, case)
    goldens = sorted((cdir / "golden").glob("*.npy"))
    if not goldens:
        raise FileNotFoundError("golden 输出不存在")
    report = getattr(case, "npu_report", None)
    if report is None:
        p = cdir / "npu" / "report.json"
        report = json.loads(p.read_text("utf-8"))
    sim = Path(report["sim_dump"])
    actual = np.fromfile(sim, dtype=np.float32)

    golden = np.load(goldens[0], allow_pickle=False)  # 已知限制：仅首输出张量
    result = compare_arrays(golden, actual)
    out_dir = cdir / "compare"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
    case.compare_result = result
    if not result["pass"]:
        # 余弦不达标 → suspected_defect（不回炉，保留现场）
        raise RuntimeError(
            f"精度超阈: cosine={result['cosine']} < {result['threshold']}"
            f" (max_abs={result['max_abs']:.4g})")
    return {"cosine": result["cosine"], "max_abs": result["max_abs"],
            "p95": result["p95_abs"]}
