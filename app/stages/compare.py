"""Compare every Golden output with its corresponding simulator dump."""

from __future__ import annotations

import json
from pathlib import Path
import re

import numpy as np

from ..compare import compare_arrays
from ..core.runner import Case, Job, JobManager


def _match_dumps(goldens: list[Path], dumps: list[Path]) -> dict[str, Path]:
    if len(goldens) == len(dumps) == 1:
        return {goldens[0].stem: dumps[0]}
    by_name: dict[str, list[Path]] = {}
    for dump in dumps:
        match = re.fullmatch(r"(.+)\.\d+\.\d+", dump.stem)
        name = match[1] if match else dump.stem
        by_name.setdefault(name, []).append(dump)
    missing = [g.stem for g in goldens if len(by_name.get(g.stem, [])) != 1]
    if missing:
        raise ValueError("仿真输出缺失或无法唯一匹配：" + ", ".join(missing))
    return {g.stem: by_name[g.stem][0] for g in goldens}


async def run_compare(mgr: JobManager, job: Job, case: Case) -> dict:
    cdir = mgr.case_dir(job, case)
    goldens = sorted((cdir / "golden").glob("*.npy"))
    if not goldens:
        raise FileNotFoundError("golden 输出不存在")
    report = case.npu_report
    if report is None:
        report = json.loads((cdir / "npu" / "report.json").read_text("utf-8"))
    dumps = [Path(path) for path in (report.get("sim_dumps") or [report["sim_dump"]])]
    if not report.get("sim_dumps") and len(goldens) > 1:
        dumps = sorted(dumps[0].parent.glob("*.bin"))
    out_dir = cdir / "compare"
    out_dir.mkdir(parents=True, exist_ok=True)

    def save(detail):
        (out_dir / "report.json").write_text(json.dumps(detail, ensure_ascii=False, indent=2), "utf-8")
        case.compare_result = detail

    try:
        by_name = _match_dumps(goldens, dumps)
    except ValueError as exc:
        save({"pass": False, "error": str(exc), "expected_outputs": len(goldens),
              "outputs": 0, "cosine": None, "max_abs": None, "p95_abs": None})
        raise

    details = {}
    for golden_path in goldens:
        name = golden_path.stem
        dump = by_name[name]
        golden = np.load(golden_path, allow_pickle=False)
        actual = np.fromfile(dump, dtype=np.float32)
        result = compare_arrays(golden, actual)
        details[name] = {**result, "dump": dump.name}

    invalid = {name: result for name, result in details.items() if not result["pass"]}
    valid_metrics = [result for result in details.values() if result["cosine"] is not None]
    summary = {
        "pass": not invalid, "outputs": len(details), "expected_outputs": len(goldens),
        "cosine": min((result["cosine"] for result in valid_metrics), default=None),
        "max_abs": max((result["max_abs"] for result in valid_metrics), default=None),
        "p95_abs": max((result["p95_abs"] for result in valid_metrics), default=None),
        "threshold": next(iter(details.values()))["threshold"],
    }
    save({**summary, "tensors": details})
    if invalid:
        failures = [
            f"{name}: {result.get('reason') or ('cosine=' + str(result['cosine']))}"
            for name, result in invalid.items()
        ]
        raise RuntimeError("精度验证失败：" + "；".join(failures))
    return summary
