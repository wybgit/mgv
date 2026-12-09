"""Compare every Golden output with its corresponding simulator dump."""

from __future__ import annotations

import json
from pathlib import Path
import re

import numpy as np

from ..compare import PrecisionPolicy, compare_arrays
from ..core.runner import Case, Job, JobManager


def match_output_dumps(goldens: list[Path], dumps: list[Path]) -> dict[str, Path]:
    if len(goldens) == len(dumps) == 1:
        return {goldens[0].stem: dumps[0]}
    by_name: dict[str, list[Path]] = {}
    for dump in dumps:
        match = re.fullmatch(r"(.+)\.\d+\.\d+", dump.stem)
        name = match[1] if match else dump.stem
        by_name.setdefault(name, []).append(dump)
    expected = {g.stem for g in goldens}
    missing = sorted(name for name in expected if len(by_name.get(name, [])) != 1)
    if missing:
        raise ValueError("仿真输出缺失或无法唯一匹配：" + "、".join(missing))
    extra = sorted(by_name.keys() - expected)
    if extra:
        raise ValueError("仿真包含未预期的输出：" + "、".join(extra))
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
    policy = PrecisionPolicy.model_validate(job.options.get("precision") or {})
    policy_report = {
        "precision_policy": policy.model_dump(mode="json"),
        "expected_outputs": len(goldens),
        "unused_output_overrides": sorted(policy.outputs.keys() - {path.stem for path in goldens}),
        "simulator_shape_verified": False,
    }

    def save(detail):
        (out_dir / "report.json").write_text(json.dumps(detail, ensure_ascii=False, indent=2), "utf-8")
        case.compare_result = detail

    try:
        by_name = match_output_dumps(goldens, dumps)
    except ValueError as exc:
        save({**policy_report, "pass": False, "error": str(exc), "mapping": "invalid",
              "threshold": policy.default.cosine_min, "outputs": 0,
              "cosine": None, "max_abs": None, "p95_abs": None})
        raise

    details = {}
    observed_shapes = report.get("sim_output_shapes") or {}
    for golden_path in goldens:
        name = golden_path.stem
        dump = by_name[name]
        golden = np.load(golden_path, allow_pickle=False)
        actual = np.fromfile(dump, dtype=np.float32)
        thresholds = policy.thresholds_for(name)
        result = compare_arrays(golden, actual, thresholds.cosine_min,
                                atol=thresholds.atol, rtol=thresholds.rtol)
        actual_shape = observed_shapes.get(name)
        if actual_shape is None and len(goldens) == len(observed_shapes) == 1:
            actual_shape = next(iter(observed_shapes.values()))
        golden_shape = list(golden.shape)
        shape_matches = actual_shape == golden_shape if actual_shape is not None else None
        if shape_matches is False:
            result.update({"pass": False, "reason": "shape_mismatch"})
        details[name] = {**result, "dump": dump.name, "golden_shape": golden_shape,
                         "simulator_shape": actual_shape, "simulator_shape_matches": shape_matches}

    invalid = {name: result for name, result in details.items() if not result["pass"]}
    valid_metrics = [result for result in details.values() if result["cosine"] is not None]
    summary = {
        **policy_report,
        "pass": not invalid, "outputs": len(details),
        "simulator_shape_verified": all(result["simulator_shape_matches"] is True for result in details.values()),
        "sim_shape_source": report.get("sim_shape_source"),
        "mapping": "single_output" if len(details) == 1 else "by_output_name",
        "failed_outputs": sorted(invalid),
        "cosine": min((result["cosine"] for result in valid_metrics), default=None),
        "max_abs": max((result["max_abs"] for result in valid_metrics), default=None),
        "p95_abs": max((result["p95_abs"] for result in valid_metrics), default=None),
        "threshold": policy.default.cosine_min,
    }
    save({**summary, "tensors": details})
    if invalid:
        failures = [
            f"{name}: {result['reason']}"
            for name, result in invalid.items()
        ]
        raise RuntimeError("精度验证失败：" + "；".join(failures))
    return summary
