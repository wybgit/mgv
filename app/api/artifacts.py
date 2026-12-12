"""产物文件查看/下载：npy 统计、bin 数值面板、json/txt 高亮、通用下载。"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse

from ..config import JOBS_DIR
from .jobs import create_jobs_router  # noqa: F401 — re-export 用

MAX_PREVIEW_BYTES = 8 * 1024 * 1024


def _preview_values(values: np.ndarray) -> list[float | None]:
    return [float(value) if np.isfinite(value) else None for value in values]


def create_artifacts_router() -> APIRouter:
    r = APIRouter()

    def safe_path(job_id: str, rel: str) -> Path:
        base = (JOBS_DIR / job_id).resolve()
        target = (base / rel).resolve()
        if base.parent != JOBS_DIR.resolve() or base not in target.parents:
            raise HTTPException(400, "路径越界")
        if not target.is_file():
            raise HTTPException(404, "file not found")
        return target

    @r.get("/api/jobs/{job_id}/files")
    async def view_file(job_id: str, path: str = Query(...),
                        mode: str = Query("auto")):
        """mode: auto(按后缀预览)/download(强制下载)"""
        f = safe_path(job_id, path)
        if mode == "download":
            return FileResponse(f, filename=f.name)
        suffix = f.suffix.lower()
        if mode == "tail" and suffix == ".log":
            with f.open("rb") as stream:
                stream.seek(max(0, f.stat().st_size - 65536))
                content = stream.read(65536)
            return PlainTextResponse(content.decode("utf-8", errors="replace"),
                                     headers={"Cache-Control": "no-store"})
        if suffix == ".npy":
            arr = np.load(f, allow_pickle=False)
            flat = arr.ravel()
            finite = flat[np.isfinite(flat)]
            stats = {
                "shape": list(arr.shape), "dtype": str(arr.dtype),
                "min": float(finite.min()) if finite.size else None,
                "max": float(finite.max()) if finite.size else None,
                "mean": float(finite.mean(dtype=np.float64)) if finite.size else None,
                "head16": _preview_values(flat[:16]),
            }
            return {"kind": "npy", **stats}
        if suffix == ".json":
            try:
                return {"kind": "json", "data": json.loads(f.read_text("utf-8"))}
            except (json.JSONDecodeError, UnicodeDecodeError):
                pass
        if suffix in (".txt", ".md", ".log", ".py", ".cfg", ".ini", ".csv", ".dot"):
            with f.open("rb") as stream:
                text = stream.read(MAX_PREVIEW_BYTES).decode("utf-8", errors="replace")
            return PlainTextResponse(text)
        if suffix == ".onnx":
            # netron 前端 XHR 拉原始字节渲染（同源，无 CORS 问题）
            return FileResponse(f, media_type="application/octet-stream",
                                filename=f.name)
        if suffix == ".bin":
            size = f.stat().st_size
            if size % 4 == 0:
                arr = np.fromfile(f, dtype=np.float32, count=min(size // 4, 64))
                return {"kind": "bin-f32", "size": size,
                        "head": _preview_values(arr)}
            return {"kind": "bin", "size": size}
        return FileResponse(f)  # om/未知类型直接下载

    return r
