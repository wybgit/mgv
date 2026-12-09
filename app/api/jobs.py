"""Job REST API：提交/列表/详情/生命周期/删除/单 case 重跑。"""

from __future__ import annotations

import asyncio
import tempfile
import zipfile
from pathlib import Path
from typing import Annotated, Callable, Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints
from starlette.background import BackgroundTask

from ..compare import PrecisionPolicy
from .. import config
from ..harness.seeds import uploaded_seed_context
from ..llm.client import LLMError
from ..scenarios import list_scenarios, save_scenario, scenario_history
from ..core.runner import JobManager
from ..core.events import EventStore

router = APIRouter()


class JobOptions(BaseModel):
    do_convert: bool = True
    do_golden: bool = True
    do_atc: bool = True
    do_funcsim: bool = True
    do_analyze: bool = True
    retry_budget: int = Field(default=3, ge=0, le=10)
    soc: str = "Hi3519DV500"
    use_platform_profile: bool = False
    continuous: bool = False
    precision: PrecisionPolicy | None = None


PromptText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12000)]
ShortName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class SubmitBody(BaseModel):
    prompt: PromptText
    options: JobOptions | None = None
    scenario_ids: list[str] = Field(default_factory=list, max_length=8)
    seed_id: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")] | None = None


class ScenarioBody(BaseModel):
    name: ShortName
    prompts: list[PromptText] = Field(min_length=1, max_length=8)
    source: str = Field(default="", max_length=500)
    targets: list[Literal["Hi3516CV610", "Hi3519DV500"]] = Field(default_factory=list, max_length=2)
    operators: list[ShortName] = Field(default_factory=list, max_length=16)
    toolkits: list[ShortName] = Field(default_factory=list, max_length=16)
    expected: str = Field(default="", max_length=1000)
    validation: Literal["draft", "verified"] = "draft"
    version: int | None = Field(default=None, ge=1)


class AddTaskBody(BaseModel):
    name: ShortName
    intent: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class RerunBody(BaseModel):
    from_stage: str | None = None
    note: str | None = None
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=65536)] | None = None


class SupplementBody(BaseModel):
    prompt: PromptText


class ApplySupplementBody(BaseModel):
    token: str
    indexes: list[int] = Field(min_length=1, max_length=8)


def create_jobs_router(get_manager: Callable[[], JobManager],
                       get_store: Callable[[], EventStore]) -> APIRouter:
    r = APIRouter()

    @r.post("/api/jobs")
    async def submit(body: SubmitBody):
        mgr = get_manager()
        try:
            prompt = body.prompt
            options = body.options.model_dump() if body.options else {}
            if body.seed_id:
                path = config.DATA_DIR / "onnx-seeds" / (body.seed_id + ".onnx")
                try:
                    context = await asyncio.to_thread(uploaded_seed_context, path, body.seed_id)
                except OSError as exc:
                    raise ValueError("无法读取上传的 ONNX 模型，请重新上传") from exc
                prompt += "\n\n" + context
                options["seed_reference"] = {"kind": "upload", "seed_id": body.seed_id,
                                             "model_sha256": body.seed_id, "prompt_context": context}
            job_id = await mgr.submit(prompt, options, body.scenario_ids)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"job_id": job_id}

    @r.get("/api/scenarios")
    async def scenarios():
        return list_scenarios()

    @r.post("/api/scenarios", status_code=201)
    async def create_scenario(body: ScenarioBody):
        try:
            return save_scenario(body.name, body.prompts, body.model_dump(exclude={"name", "prompts", "version"}))
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @r.get("/api/scenarios/{scenario_id}/versions")
    async def versions(scenario_id: str):
        try:
            return scenario_history(scenario_id)
        except KeyError as exc:
            raise HTTPException(404, "场景不存在") from exc

    @r.put("/api/scenarios/{scenario_id}")
    async def update_scenario(scenario_id: str, body: ScenarioBody):
        try:
            return save_scenario(body.name, body.prompts, body.model_dump(exclude={"name", "prompts", "version"}),
                                 scenario_id, body.version)
        except KeyError as exc:
            raise HTTPException(404, "场景不存在") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @r.get("/api/jobs")
    async def list_jobs(status: str | None = None, q: str | None = None):
        mgr = get_manager()
        return await mgr.list_jobs(status=status, q=q)

    @r.get("/api/jobs/{job_id}")
    async def job_snapshot(job_id: str):
        snap = await get_manager().job_snapshot(job_id)
        if snap is None:
            raise HTTPException(404, "job not found")
        return snap

    @r.post("/api/jobs/{job_id}/tasks", status_code=201)
    async def add_task(job_id: str, body: AddTaskBody):
        try:
            case_id = await get_manager().add_task(job_id, body.name, body.intent)
        except KeyError:
            raise HTTPException(404, "任务不存在")
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"case_id": case_id}

    @r.post("/api/jobs/{job_id}/revise", status_code=202)
    async def revise(job_id: str, body: SupplementBody):
        try:
            new_id = await get_manager().revise_plan(job_id, body.prompt)
        except KeyError as exc:
            raise HTTPException(404, "原任务不存在") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"job_id": new_id}

    @r.post("/api/jobs/{job_id}/supplement/preview")
    async def preview_supplement(job_id: str, body: SupplementBody):
        try:
            return await get_manager().preview_supplement(job_id, body.prompt)
        except KeyError:
            raise HTTPException(404, "任务不存在")
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(502, str(exc)) from exc

    @r.post("/api/jobs/{job_id}/supplement/apply", status_code=201)
    async def apply_supplement(job_id: str, body: ApplySupplementBody):
        try:
            case_ids = await get_manager().apply_supplement(job_id, body.token, body.indexes)
        except KeyError:
            raise HTTPException(404, "任务不存在")
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"case_ids": case_ids}

    @r.post("/api/jobs/{job_id}/analysis", status_code=202)
    async def start_analysis(job_id: str):
        try:
            get_manager().start_analysis(job_id)
        except KeyError:
            raise HTTPException(404, "任务不存在")
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"status": "running"}

    @r.post("/api/jobs/{job_id}/coverage")
    async def analyze_coverage(job_id: str):
        mgr = get_manager()
        if job_id not in mgr.jobs:
            raise HTTPException(404, "任务不存在")
        if not mgr.jobs[job_id].cases:
            raise HTTPException(409, "尚无用例可供分析")
        try:
            return await mgr.analyze_coverage(job_id)
        except asyncio.TimeoutError as exc:
            raise HTTPException(504, "完备度分析在 120 秒内未完成，可能仍在等待 LLM 资源或生成结果") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        except (LLMError, RuntimeError) as exc:
            get_store().emit(job_id, "stage.log", {"line": f"完备度分析失败：{exc}", "level": "warn"},
                             stage="coverage")
            raise HTTPException(502, str(exc)[:300]) from exc

    @r.post("/api/jobs/{job_id}/cancel")
    async def cancel(job_id: str):
        ok, msg = await get_manager().cancel(job_id)
        if not ok:
            raise HTTPException(409, msg)
        return {"ok": True, "message": msg}

    @r.post("/api/jobs/{job_id}/pause")
    async def pause(job_id: str):
        ok, msg = await get_manager().pause(job_id)
        if not ok:
            raise HTTPException(409, msg)
        return {"ok": True, "message": msg}

    @r.post("/api/jobs/{job_id}/resume")
    async def resume(job_id: str):
        ok, msg = await get_manager().resume(job_id)
        if not ok:
            raise HTTPException(409, msg)
        return {"ok": True, "message": msg}

    @r.delete("/api/jobs/{job_id}")
    async def delete(job_id: str):
        ok, msg = await get_manager().delete(job_id)
        if not ok:
            raise HTTPException(409, msg)
        return {"ok": True, "message": msg}

    @r.post("/api/jobs/{job_id}/cases/{case_id}/rerun")
    async def rerun(job_id: str, case_id: str, body: RerunBody):
        ok, msg = await get_manager().rerun_case(job_id, case_id,
                                                 from_stage=body.from_stage, prompt=body.prompt)
        if not ok:
            raise HTTPException(409, msg)
        return {"ok": True, "message": msg}

    @r.get("/api/jobs/{job_id}/cases/{case_id}/stages/{stage}")
    async def stage_detail(job_id: str, case_id: str, stage: str, attempt: int | None = None):
        out = await get_manager().stage_detail(job_id, case_id, stage, attempt)
        if out is None:
            raise HTTPException(404, "not found")
        return out

    @r.get("/api/jobs/{job_id}/download")
    async def download(job_id: str):
        mgr = get_manager()
        snap = await mgr.job_snapshot(job_id)
        if snap is None:
            raise HTTPException(404, "job not found")
        job_dir = mgr.job_dir(job_id)
        archive_name = f"{job_id}.zip"

        def build_archive() -> Path:
            with tempfile.NamedTemporaryFile(prefix="mgv-export-", suffix=".zip", delete=False) as handle:
                target = Path(handle.name)
            try:
                with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
                    for f in sorted(job_dir.rglob("*")):
                        if not f.is_file() or f == job_dir / archive_name:
                            continue
                        try:
                            zf.write(f, f.relative_to(job_dir))
                        except FileNotFoundError:
                            # A running stage can replace a temporary output while an export is built.
                            continue
            except BaseException:
                target.unlink(missing_ok=True)
                raise
            return target

        zpath = await asyncio.to_thread(build_archive)
        return FileResponse(zpath, filename=archive_name,
                            background=BackgroundTask(zpath.unlink, missing_ok=True))

    return r
