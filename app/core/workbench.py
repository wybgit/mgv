"""Published artifacts for the task and one selected execution attempt."""

from itertools import islice

from ..harness.agents import discussion

TERMINAL = {"passed", "failed", "cancelled", "interrupted"}
STAGE_DIRECTORIES = {
    "generate": "generate", "ir_check": "ir_check", "onnx_build": "onnx_build",
    "golden": "golden", "atc_compile": "npu", "compare": "compare",
}


def workbench_snapshot(manager, job, case_id, attempt):
    root = manager.job_dir(job.job_id).resolve()
    files = []
    seen = set()

    def add(path, stage, live=False, failed=False):
        try:
            if path.is_symlink() or not path.is_file() or root not in path.resolve().parents:
                return
            rel = path.relative_to(root).as_posix()
            if rel in seen:
                return
            size = path.stat().st_size
        except OSError:
            return
        seen.add(rel)
        files.append({"path": rel, "size": size, "stage": stage, "live": live, "failed": failed,
                      "case_id": case_id if stage not in ("plan", "analyze") else None})

    for path in sorted((root / "agent").glob("plan-v*.json")):
        add(path, "plan")
    if job.analysis_status in TERMINAL:
        for path in (root / "analysis").glob("*"):
            add(path, "analyze")
    if case_id is not None:
        case = next((candidate for candidate in job.cases if candidate.case_id == case_id), None)
        if case is None:
            raise KeyError(case_id)
        attempt = case.attempt if attempt is None else attempt
        if attempt == case.attempt:
            stages = case.stages.copy()
        elif attempt in case.history:
            stages = case.history[attempt]["stages"]
        else:
            raise KeyError(attempt)
        directory = manager.case_dir(job, case, attempt).resolve()
        for stage, name in STAGE_DIRECTORIES.items():
            state = stages.get(stage, {}).get("status")
            source = directory / name
            if stage == "atc_compile" and state == "running":
                add(source / "oneclick.log", stage, live=True)
            if state in TERMINAL:
                paths = (path for path in source.rglob("*")
                         if path.is_file() and not path.name.startswith("."))
                for path in sorted(islice(paths, 400)):
                    if stage == "generate" and state != "passed" and path.name == "ir.json":
                        continue
                    if stage == "onnx_build" and state != "passed" and path.suffix == ".onnx" and not (source / "contract.json").is_file():
                        continue
                    add(path, stage, failed=state == "failed")
        if case.status in TERMINAL or attempt != case.attempt:
            add(root / "analysis" / "cases" / case.case_id / f"attempt_{attempt}.json", "case_analysis")
    return {"messages": discussion(root), "files": files, "attempt": attempt}
