"""Configuration and evidence for a resumable Conv campaign."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..config import write_json
from .spec import ConvSweep
from .target import Target


class CampaignConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sweep: ConvSweep
    cases_per_round: int = Field(default=4, ge=1, le=16)
    max_rounds: int | None = Field(default=2, ge=1, le=128)
    max_cases: int = Field(default=24, ge=1, le=128)
    retention: Literal["all", "failures"] = "all"
    target: Target | None = None
    activation: Literal["Relu"] | None = None
    round_timeout_s: int | None = Field(default=1200, ge=60, le=3600)
    max_disk_mb: int | None = Field(default=None, ge=128, le=102400)


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else _chunk_hash(stream)


def _chunk_hash(stream) -> str:
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def record_evidence(manager, job, case) -> dict:
    attempt = manager.case_dir(job, case)
    attempt.mkdir(parents=True, exist_ok=True)
    model = attempt / "onnx_build" / "model.onnx"
    input_dir = model.parent / "input"
    manifest = {
        "case_id": case.case_id, "round": case.harness_round, "attempt": case.attempt,
        "spec": case.harness_spec, "status": case.status,
        "requested_target": job.options["harness"].get("target"),
        "configured_image": job.options.get("docker_image") if job.options.get("do_atc") else None,
        "image_id": job.options.get("docker_image_id"),
        "stages": case.stages,
        "model_sha256": _sha256(model) if model.is_file() else None,
        "inputs_sha256": {item.name: _sha256(item) for item in sorted(input_dir.glob("*.bin"))},
    }
    for source, key in (("npu/report.json", "backend"), ("npu/target.json", "target_evidence")):
        path = attempt / source
        if path.is_file():
            manifest[key] = json.loads(path.read_text(encoding="utf-8"))

    manifest["retention"] = {"policy": "all", "planned_cleanup": []}
    write_json(attempt / "harness-evidence.json", manifest)
    return manifest["retention"]
