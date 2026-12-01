"""精度比对：golden vs NPU 仿真输出。余弦相似度 0.95 阈值 + top-5 误差定位。"""

from __future__ import annotations

import numpy as np

COSINE_THRESHOLD = 0.95


def compare_arrays(golden: np.ndarray, actual: np.ndarray,
                   threshold: float = COSINE_THRESHOLD) -> dict:
    g = np.asarray(golden, dtype=np.float64).ravel()
    a = np.asarray(actual, dtype=np.float64).ravel()
    size_mismatch = g.shape != a.shape
    valid = not size_mismatch and g.size > 0 and bool(np.isfinite(g).all() and np.isfinite(a).all())
    if not valid:
        reason = "size_mismatch" if size_mismatch else "empty_output" if not g.size else "nonfinite"
        return {"pass": False, "threshold": threshold, "cosine": None,
                "size_mismatch": size_mismatch, "reason": reason,
                "golden_values": int(g.size), "actual_values": int(a.size),
                "max_abs": None, "p95_abs": None, "top5": []}

    gn, an = np.linalg.norm(g), np.linalg.norm(a)
    cosine = float(np.dot(g, a) / (gn * an)) if gn > 0 and an > 0 else \
        (1.0 if gn == an == 0 else 0.0)
    diff = np.abs(g - a)
    rel = diff / (np.abs(g) + 1e-8)
    top5_idx = np.argsort(diff)[-5:][::-1]
    return {
        "cosine": round(cosine, 6),
        "threshold": threshold,
        "pass": bool(cosine >= threshold),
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
