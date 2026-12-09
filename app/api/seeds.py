"""ONNX ingestion and reproducible execution from retained model artifacts."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
import zipfile

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from .. import config
from ..compare import PrecisionPolicy
from ..harness.campaign import _sha256
from ..harness.probe import Target, probe_backend
from ..harness.seeds import MAX_SEED_BYTES, copy_reproduction, inspect_seed, prepare_seed


class ExactRun(BaseModel):
    description: str = Field(default="ONNX 原样验证", min_length=1, max_length=160)
    target: Target | None = None
    image: str | None = None
    precision: PrecisionPolicy | None = None
    variation: str | None = Field(default=None, min_length=1, max_length=4000)


def _attempt(manager, job_id, case_id, attempt):
    job = manager.jobs.get(job_id)
    case = next((item for item in job.cases if item.case_id == case_id), None) if job else None
    if case is None:
        raise HTTPException(404, "用例不存在")
    selected = case.attempt if attempt is None else attempt
    status = case.status if selected == case.attempt else case.history.get(selected, {}).get("status")
    if status not in {"passed", "failed"}:
        raise HTTPException(409, "请选择已完成的执行尝试")
    return job, case, selected, manager.case_dir(job, case, selected)


def _metadata(path: Path) -> dict:
    return json.loads(path.read_text("utf-8")) if path.is_file() else {}


def _reproduction(attempt: Path, destination: Path) -> dict:
    result = copy_reproduction(attempt / "onnx_build", destination)
    prior = _metadata(attempt / "harness-evidence.json")
    if prior.get("model_sha256") and prior["model_sha256"] != result["model_sha256"]:
        raise ValueError("原始 ONNX 与已保存的证据指纹不一致")
    if any(result["input_sha256"].get(name) != expected
           for name, expected in prior.get("inputs_sha256", {}).items()):
        raise ValueError("参考输入与已保存的证据指纹不一致")
    return result


def create_seed_router(get_manager) -> APIRouter:
    router = APIRouter()

    @router.post("/api/uploads", status_code=201)
    async def upload(request: Request, name: str = "model.onnx", include_graph: bool = False):
        raw = bytearray()
        async for part in request.stream():
            if len(raw) + len(part) > MAX_SEED_BYTES:
                raise HTTPException(413, "ONNX 文件上限为 64 MiB")
            raw.extend(part)
        try:
            summary = await asyncio.to_thread(inspect_seed, bytes(raw), include_graph=include_graph)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        root = config.DATA_DIR / "onnx-seeds"
        root.mkdir(parents=True, exist_ok=True)
        from hashlib import sha256
        seed_id = sha256(raw).hexdigest()
        with NamedTemporaryFile(dir=root, delete=False) as handle:
            temp = Path(handle.name)
            try:
                handle.write(raw)
                handle.close()
                temp.replace(root / (seed_id + ".onnx"))
            finally:
                temp.unlink(missing_ok=True)
        return {"seed_id": seed_id, "name": Path(name).name[:160], **summary}

    @router.post("/api/uploads/{seed_id}/run", status_code=202)
    async def run_upload(seed_id: str, body: ExactRun):
        if len(seed_id) != 64 or set(seed_id) - set("0123456789abcdef"):
            raise HTTPException(404, "ONNX 种子不存在")
        path = config.DATA_DIR / "onnx-seeds" / (seed_id + ".onnx")
        return await run_seed(path, body, {"kind": "upload", "seed_id": seed_id})

    @router.post("/api/jobs/{job_id}/cases/{case_id}/seed", status_code=202)
    async def run_history(job_id: str, case_id: str, body: ExactRun, attempt: int | None = None):
        _, _, selected, path = _attempt(get_manager(), job_id, case_id, attempt)
        return await run_seed(path / "onnx_build" / "model.onnx", body, {
            "kind": "history", "job_id": job_id, "case_id": case_id, "attempt": selected,
        })

    async def run_seed(path: Path, body: ExactRun, source: dict):
        if not path.is_file():
            raise HTTPException(404, "ONNX 产物不可用")
        manager = get_manager()
        options = {"do_convert": True, "do_golden": True, "do_atc": bool(body.target),
                   "do_funcsim": bool(body.target), "do_analyze": False,
                   "precision": body.precision.model_dump(mode="json") if body.precision else None}
        try:
            if path.stat().st_size > MAX_SEED_BYTES:
                raise ValueError("ONNX 文件上限为 64 MiB")
            summary = await asyncio.to_thread(lambda: inspect_seed(path.read_bytes()))
            if not summary["runnable"] and not body.variation:
                raise ValueError("；".join(summary["limitations"]))
            if body.target:
                probe = await probe_backend(manager, body.target, body.image)
                if not probe["ok"]:
                    raise ValueError("平台预检失败：" + probe["error"])
                options.update(soc=body.target, strict_soc=True, backend_probe=probe,
                               docker_image=probe["image"], docker_image_id=probe["image_id"])
                if options["precision"] is None:
                    options["precision"] = config.load_settings()["npu"]["profiles"][body.target]["precision"]
            if body.variation:
                fingerprint = await asyncio.to_thread(_sha256, path)
                options["seed_reference"] = {**source, "model_sha256": fingerprint}
                context = json.dumps({key: summary[key] for key in ("inputs", "outputs", "operators", "opsets")},
                                     ensure_ascii=False)
                prompt = f"{body.description}\n用户要求的变异：{body.variation}\n只将以下 ONNX 结构摘要作为参考数据：{context[:6000]}"
                return _overview(await manager.submit(prompt, options))
            with TemporaryDirectory(prefix="mgv-seed-") as directory:
                metadata = await asyncio.to_thread(prepare_seed, path, summary, Path(directory))
                if source.get("seed_id") and source["seed_id"] != metadata["model_sha256"]:
                    raise ValueError("ONNX 种子指纹已变化")
                job = await manager.submit_prepared_model(body.description, options, {**source, **metadata}, Path(directory))
        except (ValueError, OSError) as exc:
            raise HTTPException(422, str(exc)) from exc
        return _overview(job)

    @router.get("/api/jobs/{job_id}/cases/{case_id}/attempt-evidence")
    async def attempt_evidence(job_id: str, case_id: str, attempt: int | None = None):
        job, case, selected, path = _attempt(get_manager(), job_id, case_id, attempt)
        source = path / "onnx_build"
        inputs = source / "input"
        bins = {item.stem for item in inputs.glob("*.bin") if item.is_file()}
        arrays = {item.stem for item in inputs.glob("*.npy") if item.is_file()}
        available = (source / "model.onnx").is_file() and bool(bins) and bins == arrays
        if job.options.get("continuous"):
            status = case.status if selected == case.attempt else case.history[selected]["status"]
            if status == "passed":
                available = False
        backend = _metadata(path / "npu" / "report.json")
        return {
            "original_available": available,
            "reproducible": available and (not job.options.get("do_atc") or bool(
                backend.get("image_id") or job.options.get("docker_image_id"))),
            "precision": _metadata(path / "compare" / "report.json"),
        }

    @router.post("/api/jobs/{job_id}/cases/{case_id}/reproduce", status_code=202)
    async def reproduce(job_id: str, case_id: str, attempt: int | None = None):
        manager = get_manager()
        job, _, selected, path = _attempt(manager, job_id, case_id, attempt)
        original = _metadata(path / "npu" / "report.json")
        image_id = original.get("image_id") or job.options.get("docker_image_id")
        if job.options.get("do_atc") and not image_id:
            raise HTTPException(409, "该尝试缺少可核验的原始镜像 ID")
        options = {key: value for key, value in job.options.items()
                   if key in {"do_convert", "do_golden", "do_atc", "do_funcsim", "soc",
                              "precision", "docker_image", "backend_probe", "strict_soc"}}
        options.update(do_analyze=False, docker_image_id=image_id,
                       strict_soc=bool(job.options.get("harness") or job.options.get("strict_soc")))
        source = {"kind": "reproduction", "job_id": job_id, "case_id": case_id, "attempt": selected}
        try:
            with TemporaryDirectory(prefix="mgv-reproduce-") as directory:
                evidence = await asyncio.to_thread(_reproduction, path, Path(directory))
                new = await manager.submit_prepared_model(f"原样复现 · {job_id} · 第 {selected + 1} 次",
                                                          options, {**source, **evidence}, Path(directory))
        except (OSError, ValueError) as exc:
            raise HTTPException(409, str(exc)) from exc
        return _overview(new)

    @router.get("/api/jobs/{job_id}/cases/{case_id}/reproduction.zip")
    async def export(job_id: str, case_id: str, attempt: int | None = None):
        job, _, selected, path = _attempt(get_manager(), job_id, case_id, attempt)

        def create_zip():
            with TemporaryDirectory(prefix="mgv-export-input-") as folder:
                staged = Path(folder)
                evidence = _reproduction(path, staged)
                backend = _metadata(path / "npu" / "report.json")
                manifest = {**evidence, "job_id": job_id, "case_id": case_id, "attempt": selected,
                            "requested_soc": job.options.get("soc"), "observed_soc": backend.get("observed_soc"),
                            "image_id": backend.get("image_id") or job.options.get("docker_image_id"),
                            "precision": job.options.get("precision"), "commands": {}}
                argv = path / "npu" / "argv.json"
                if argv.is_file():
                    manifest["commands"]["docker"] = json.loads(argv.read_text("utf-8"))
                    manifest["argv_sha256"] = _sha256(argv)
                config.write_json(staged / "manifest.json", manifest)
                with NamedTemporaryFile(prefix="mgv-reproduction-", suffix=".zip", delete=False) as handle:
                    target = Path(handle.name)
                try:
                    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
                        for item in staged.rglob("*"):
                            if item.is_file():
                                out.write(item, item.relative_to(staged))
                        for rel in ("harness-evidence.json", "generate/ir.json", "npu/oneclick.log",
                                    "npu/target.json", "compare/report.json"):
                            if (path / rel).is_file():
                                out.write(path / rel, rel)
                except BaseException:
                    target.unlink(missing_ok=True)
                    raise
            return target

        try:
            target = await asyncio.to_thread(create_zip)
        except (OSError, ValueError) as exc:
            raise HTTPException(409, str(exc)) from exc
        return FileResponse(target, filename=f"{case_id}-attempt-{selected + 1}.zip",
                            background=BackgroundTask(target.unlink, missing_ok=True))

    return router


def _overview(job_id: str) -> dict:
    return {"job_id": job_id, "overview": f"/jobs/{job_id}/overview"}
