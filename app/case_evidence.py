"""Portable execution evidence and local replay environment settings."""

from __future__ import annotations

from hashlib import sha256

import numpy
import onnx
from pydantic import BaseModel, ConfigDict, Field

from .compare import PrecisionPolicy
from .core.runner import STAGE_OPT, STAGE_ORDER
from .harness.target import Target

PIPELINE_OPTIONS = ("do_golden", "do_atc", "do_funcsim", "do_analyze")


class ExecutionEnvironment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    soc: Target | None = None
    image: str | None = Field(default=None, max_length=400)
    image_id: str | None = Field(default=None, max_length=128)
    pipeline: dict[str, bool] = Field(default_factory=dict, max_length=4)
    precision: PrecisionPolicy = Field(default_factory=PrecisionPolicy)
    dsl_schema: int = 1
    onnx_version: str = Field(default="", max_length=80)
    numpy_version: str = Field(default="", max_length=80)


def execution_environment(options):
    return ExecutionEnvironment(
        soc=options.get("soc"), image=options.get("docker_image"), image_id=options.get("docker_image_id"),
        pipeline={key: options.get(key, True) for key in PIPELINE_OPTIONS},
        precision=PrecisionPolicy.model_validate(options.get("precision") or {}),
        onnx_version=onnx.__version__, numpy_version=numpy.__version__,
    )


def reproduction_options(settings, archived=None):
    soc = archived.soc if archived else settings["npu"]["soc"]
    profiles = settings["npu"]["profiles"]
    if archived and archived.pipeline.get("do_atc") and soc not in profiles:
        raise ValueError("本机没有原目标平台的验证档案")
    profile = profiles.get(soc, {})
    options = {**settings["verify"], "do_convert": True, "soc": soc,
               "docker_image": profile.get("image", settings["npu"]["image"]),
               "precision": profile.get("precision", {}), "strict_soc": bool(profile)}
    if archived:
        options.update({key: archived.pipeline.get(key, options[key]) for key in PIPELINE_OPTIONS})
        options["precision"] = archived.precision.model_dump(mode="json")
    if not options["do_atc"]:
        options["do_funcsim"] = False
    return options


def fingerprint(path):
    if not path.is_file() or path.is_symlink():
        return None
    with path.open("rb") as stream:
        digest = sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
        return digest.hexdigest()


def fingerprints(directory):
    inputs = directory / "input"
    return {"model_sha256": fingerprint(directory / "model.onnx"),
            "inputs_sha256": {file.name: digest for file in sorted(inputs.glob("*"))
                              if file.suffix in {".npy", ".bin"} and (digest := fingerprint(file))}}


def execution_record(job, case, attempt_dir):
    stages = {}
    blocked = False
    for stage in STAGE_ORDER:
        info = case.stages.get(stage, {})
        enabled = job.options.get(STAGE_OPT[stage], True)
        enabled = enabled and (stage != "compare" or job.options.get("do_golden", True))
        enabled = enabled and (not job.options.get("model_source") or stage not in {"generate", "ir_check"})
        state = info.get("status", "skipped" if not enabled else "blocked" if blocked else "not_run")
        stage_result = {"status": state}
        for field in ("error", "triage", "elapsed_s"):
            if field in info:
                stage_result[field] = info[field][:900] if isinstance(info[field], str) else info[field]
        stages[stage] = stage_result
        blocked = blocked or state in {"failed", "cancelled", "interrupted"}
    summaries = {key: (info.get("summary") or {}) for key, info in case.stages.items()}
    comparison = summaries.get("compare", {})
    compile_result = summaries.get("atc_compile", {})
    target_path = attempt_dir / "npu" / "target.json"
    if target_path.is_file():
        import json
        try:
            target = json.loads(target_path.read_text("utf-8"))
            compile_result = {**target, **compile_result}
        except (ValueError, TypeError, OSError):
            pass
    return {
        "status": case.status, "attempt": case.attempt, "stages": stages,
        "contract_check": summaries.get("onnx_build", {}).get("contract_check", {"status": "unavailable"}),
        "precision": {key: comparison[key] for key in
                      ("cosine", "max_abs", "p95_abs", "threshold", "failed_outputs") if key in comparison},
        "target": {key: compile_result[key] for key in
                   ("requested_soc", "observed_soc", "image", "image_id", "atc_toolkits", "target_attestation")
                   if key in compile_result},
        **fingerprints(attempt_dir / "onnx_build"),
    }
