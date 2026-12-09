"""Compare Golden and simulator outputs against a versioned precision policy."""

from __future__ import annotations

from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

COSINE_THRESHOLD = 0.95


class PrecisionThresholds(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cosine_min: float = Field(default=COSINE_THRESHOLD, ge=0, le=1, allow_inf_nan=False)
    atol: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    rtol: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class OutputThresholds(PrecisionThresholds):
    cosine_min: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)


class PrecisionPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    default: PrecisionThresholds = Field(default_factory=PrecisionThresholds)
    outputs: dict[str, OutputThresholds] = Field(default_factory=dict, max_length=128)

    def thresholds_for(self, name: str) -> PrecisionThresholds:
        overrides = self.outputs.get(name)
        if overrides is None:
            return self.default
        return self.default.model_copy(update=overrides.model_dump(exclude_none=True))


def compare_arrays(golden: np.ndarray, actual: np.ndarray, threshold: float = COSINE_THRESHOLD,
                   *, atol: float | None = None, rtol: float | None = None) -> dict:
    g = np.asarray(golden, dtype=np.float64).ravel()
    a = np.asarray(actual, dtype=np.float64).ravel()
    size_mismatch = g.shape != a.shape
    limits = {"threshold": threshold, "atol": atol, "rtol": rtol}
    valid = not size_mismatch and g.size > 0 and bool(np.isfinite(g).all() and np.isfinite(a).all())
    if not valid:
        reason = "size_mismatch" if size_mismatch else "empty_output" if not g.size else "nonfinite"
        return {"pass": False, **limits, "cosine": None, "values_over_tolerance": None,
                "size_mismatch": size_mismatch, "reason": reason,
                "golden_values": int(g.size), "actual_values": int(a.size),
                "max_abs": None, "p95_abs": None, "top5": []}

    gn, an = np.linalg.norm(g), np.linalg.norm(a)
    cosine = float(np.dot(g, a) / (gn * an)) if gn > 0 and an > 0 else \
        (1.0 if gn == an == 0 else 0.0)
    cosine = min(1.0, max(-1.0, cosine))
    if cosine > 1 - 4 * np.finfo(np.float64).eps:
        cosine = 1.0
    diff = np.abs(g - a)
    abs_reference = np.abs(g)
    rel = diff / (abs_reference + 1e-8)
    values_over_tolerance = None
    if atol is not None or rtol is not None:
        allowed = (atol or 0.0) + (rtol or 0.0) * abs_reference
        values_over_tolerance = int(np.count_nonzero(diff > allowed))
    reason = "cosine_below_threshold" if cosine < threshold else None
    if values_over_tolerance:
        reason = "elementwise_tolerance" if reason is None else "cosine_and_elementwise_tolerance"
    top5_idx = np.argsort(diff)[-5:][::-1]
    return {
        "cosine": round(cosine, 6),
        **limits,
        "pass": reason is None,
        "reason": reason,
        "values_over_tolerance": values_over_tolerance,
        "max_abs": float(diff.max()) if diff.size else 0.0,
        "mean_abs": float(diff.mean()) if diff.size else 0.0,
        "p95_abs": float(np.percentile(diff, 95)) if diff.size else 0.0,
        "p99_abs": float(np.percentile(diff, 99)) if diff.size else 0.0,
        "max_rel": float(rel.max()) if rel.size else 0.0,
        "size_mismatch": size_mismatch,
        "top5": [{
            "flat_index": int(i),
            "golden": float(g[i]),
            "actual": float(a[i]),
            "abs_diff": float(diff[i]),
        } for i in top5_idx],
    }
