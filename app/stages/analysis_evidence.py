"""Collect bounded, attempt-specific input for AI attribution."""

import io
import json
from pathlib import Path
import re

import numpy as np

from ..compare import compare_arrays
from ..harness.seeds import inspect_seed
from .reference_diagnostics import initializer_finding, zero_tolerance_findings

CASE_LIMIT = 12
ARTIFACT_CASE_LIMIT = 4
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
LOG_SIGNAL = re.compile(
    r"exec_command|error|fail|warning|exception|cosine|ground truth|fake quant|"
    r"function simulator|run atc successfully|version|\[input\]|^\s*[+-]?\d+\.\d+\s+\d+\.\d+",
    re.IGNORECASE,
)
FAILURE_FILES = {
    "generate/ir.json": "DSL",
    "generate/llm_error.txt": "生成错误",
    "onnx_build/contract.json": "模型规格核对",
    "npu/target.json": "实际 SoC 和工具版本",
    "npu/oneclick.log": "ATC 与仿真日志",
    "compare/report.json": "精度比对明细",
}


def failure_materials(directory: Path):
    """Portable evidence excerpts from known artifact locations."""
    for location, label in FAILURE_FILES.items():
        is_log = location.endswith(".log")
        raw = _read(directory, location, 256 * 1024, tail=is_log)
        if raw:
            yield location, label, _excerpt(raw, 16000).encode() if is_log else raw


def _read(directory: Path, relative: str, limit: int, *, tail: bool = False):
    try:
        path = (directory / relative).resolve()
        if not path.is_relative_to(directory.resolve()) or not path.is_file():
            return None
        with path.open("rb") as stream:
            size = path.stat().st_size
            if size > limit and not tail:
                return None
            if size > limit:
                stream.seek(size - limit)
            return stream.read(limit)
    except OSError:
        return None


def _excerpt(raw: bytes, limit: int) -> str:
    lines = ANSI.sub("", raw.decode("utf-8", errors="replace")).splitlines()
    lines = [line.strip()[:850] for line in lines if line.strip() and not line.startswith("Progress:")]
    full = "\n".join(lines)
    if len(full) <= limit:
        return full
    # Keep both the conversion command and ending comparison when the log is long.
    sample = "\n".join(line for line in lines if LOG_SIGNAL.search(line)) or full
    if len(sample) <= limit:
        return "（筛选出的关键日志）\n" + sample
    half = (limit - 30) // 2
    return sample[:half] + "\n…中间日志已省略…\n" + sample[-half:]


def _json_text(directory: Path, relative: str, limit: int) -> str:
    value = _read_json(directory, relative)
    if value is None:
        return ""
    if relative == "compare/report.json" and isinstance(value, dict) and isinstance(value.get("tensors"), dict):
        tensors = value["tensors"]
        keys = sorted(tensors, key=lambda key: not (isinstance(tensors[key], dict) and tensors[key].get("pass") is False))
        value = {**value, "tensors": {key: tensors[key] for key in keys[:8]}}
    return _clip(json.dumps(value, ensure_ascii=False), limit)


def _read_json(directory: Path, relative: str):
    raw = _read(directory, relative, 512 * 1024)
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):
        return None


def _load_array(directory: Path, relative: str):
    raw = _read(directory, relative, 2 * 1024 * 1024)
    if not raw or not raw.startswith(b"\x93NUMPY"):
        return None
    try:
        return np.load(io.BytesIO(raw), allow_pickle=False)
    except (ValueError, EOFError, TypeError, OSError):
        return None


def _clip(content: str, limit: int) -> str:
    return content if len(content) <= limit else content[:limit] + " …（节选）"


def _reference_checks(directory: Path, outputs: list[str]):
    if not outputs:
        return
    candidates = list(directory.glob("npu/workspace/model_*/output/project_*/dump/float/*.npy"))
    for name in outputs[:3]:
        if not isinstance(name, str) or Path(name).name != name or name in (".", ".."):
            continue
        matching = [path for path in candidates if path.name.startswith(name + ".")
                    and all(part.isdigit() for part in path.name[len(name) + 1:-4].split("."))]
        if len(matching) != 1:
            continue
        tool_path = matching[0].relative_to(directory).as_posix()
        golden_path = f"golden/{name}.npy"
        ref_raw = _read(directory, golden_path, 2 * 1024 * 1024)
        tool_raw = _read(directory, tool_path, 2 * 1024 * 1024)
        if not ref_raw or not tool_raw or any(not raw.startswith(b"\x93NUMPY") for raw in (ref_raw, tool_raw)):
            continue
        try:
            golden, tool = (np.load(io.BytesIO(raw), allow_pickle=False) for raw in (ref_raw, tool_raw))
            if golden.shape != tool.shape or not golden.size:
                continue
            metrics = compare_arrays(golden, tool)
        except (ValueError, EOFError, TypeError, OSError):
            continue
        summary = {k: metrics[k] for k in ("cosine", "max_abs", "p95_abs")}
        yield tool_path, (f"归因前独立计算，平台 {golden_path} 对比 MindCmd 转换前 Ground Truth，"
                          f"同名张量 {name}，形状 {list(golden.shape)}。"
                          + json.dumps(summary, ensure_ascii=False))


def collect_case_artifacts(manager, job, case) -> list[dict]:
    directory = manager.case_dir(job, case)
    prefix = directory.relative_to(manager.job_dir(job.job_id)).as_posix()
    artifacts = []

    def add(source_job, base, path, text):
        if text:
            artifacts.append({"job_id": source_job, "path": f"{base}/{path}", "excerpt": text})

    def add_current(path, text):
        add(job.job_id, prefix, path, text)

    def add_finding(path, finding):
        add_current(path, finding["message"])
        artifacts[-1]["diagnostic"] = finding["code"]

    comparison = case.stages.get("compare", {}).get("summary") or {}
    report = _read_json(directory, "compare/report.json")
    report = report if isinstance(report, dict) else {}
    failed_outputs = comparison.get("failed_outputs") or report.get("failed_outputs") or []
    if failed_outputs:
        model = _read(directory, "onnx_build/model.onnx", 2 * 1024 * 1024)
        if model:
            try:
                finding = initializer_finding(model, lambda path: _load_array(directory, path), failed_outputs)
            except Exception:
                finding = None
            if finding:
                add_finding("onnx_build/model.onnx", finding)
        for finding in zero_tolerance_findings(report):
            add_finding("compare/report.json", finding)

    for path, limit in (("compare/report.json", 3200), ("npu/target.json", 1500),
                        ("generate/ir.json", 2600)):
        add_current(path, _json_text(directory, path, limit))
    for path, excerpt in _reference_checks(directory, failed_outputs):
        add_current(path, excerpt)
    for path, limit in (("npu/oneclick.log", 5800), ("npu/run/mapper_debug.log", 1400)):
        raw = _read(directory, path, 128 * 1024, tail=True)
        if raw:
            add_current(path, _excerpt(raw, limit))
    if not any(item["path"].endswith("/generate/ir.json") for item in artifacts):
        path = "onnx_build/model.onnx"
        if raw := _read(directory, path, 8 * 1024 * 1024):
            try:
                shape = inspect_seed(raw, include_graph=True).get("structure", {})
                add_current(path, "ONNX 结构摘要：" + _clip(json.dumps(shape, ensure_ascii=False), 2200))
            except (ValueError, TypeError, RecursionError):
                pass

    source = job.options.get("model_source") or {}
    if source.get("kind") == "reproduction" and (parent := manager.jobs.get(source.get("job_id"))):
        original = next((item for item in parent.cases if item.case_id == source.get("case_id")), None)
        attempt = source.get("attempt")
        if original is not None and type(attempt) is int and attempt >= 0:
            origin = manager.case_dir(parent, original, attempt)
            base = origin.relative_to(manager.job_dir(parent.job_id)).as_posix()
            for path, limit in (("compare/report.json", 1600), ("generate/ir.json", 1800)):
                add(parent.job_id, base, path, _json_text(origin, path, limit))
    return artifacts
