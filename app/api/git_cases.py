"""Configure and exchange case definitions with the configured Git repository."""

import asyncio
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path as PathParam
from pydantic import BaseModel, Field

from ..git_cases import (
    JOB_ID, MAX_CASES, export_project, fetch_project, list_projects, open_repository,
    repository_settings, validate_sources,
)
from ..case_evidence import execution_environment, reproduction_options
from ..config import load_settings
from ..tools.mindcmd_adapter import ToolError, resolve_image


class UploadCases(BaseModel):
    case_ids: list[str] = Field(min_length=1, max_length=MAX_CASES)
    preview_token: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    include_failure_evidence: bool = False


class RestoreOptions(BaseModel):
    use_archived_environment: bool = False


JobId = Annotated[str, PathParam(pattern=rf"^{JOB_ID}$")]


def create_git_cases_router(get_manager):
    router = APIRouter()
    restoring = asyncio.Lock()
    pushing = asyncio.Lock()

    @router.post("/api/git-cases/test")
    async def test_repository():
        def check():
            with open_repository(repository_settings()) as repository:
                return {"branch_exists": bool(repository.tip), "branch": repository.settings.branch,
                        "readable": True}

        try:
            return await asyncio.to_thread(check)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.get("/api/git-cases/projects")
    async def remote_projects():
        try:
            settings = repository_settings()
            config = load_settings()
            local = reproduction_options(config)

            async def local_image_id():
                if local["do_atc"] and local["docker_image"]:
                    try:
                        return await asyncio.wait_for(resolve_image(local["docker_image"]), 5)
                    except (ToolError, ValueError, asyncio.TimeoutError):
                        pass
                return None

            projects, image_id = await asyncio.gather(asyncio.to_thread(list_projects, settings), local_image_id())
            local["docker_image_id"] = image_id
            return {"projects": projects,
                    "project": settings.project, "branch": settings.branch,
                    "local_environment": execution_environment(local),
                    "available_targets": {target: profile["image"] for target, profile in config["npu"]["profiles"].items()}}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    async def publish(job_id, body, *, preview):
        manager = get_manager()
        async with pushing:
            job = manager.jobs.get(job_id)
            if job is None:
                raise HTTPException(404, "任务不存在")
            if job.status in {"running", "paused"} or job_id in manager._tasks or job_id in manager._analysis_tasks:
                raise HTTPException(409, "请等待任务执行和分析结束后上传")
            selected = set(body.case_ids)
            cases = [replace(case, stages=deepcopy(case.stages)) for case in job.cases if case.case_id in selected]
            if len(cases) != len(selected):
                raise HTTPException(422, "所选用例不属于当前任务")
            try:
                result = await asyncio.to_thread(
                    export_project, repository_settings(), replace(job, options=deepcopy(job.options)), cases,
                    manager.job_dir(job_id), preview=preview, preview_token=body.preview_token,
                    include_failure_evidence=body.include_failure_evidence,
                )
                if not preview and manager.jobs.get(job_id) is job:
                    job.options["git_upload"] = dict(result)
                    manager._persist_job(job)
                    manager.store.emit(job_id, "job.git.uploaded", result)
                return result
            except (ValueError, OSError) as exc:
                raise HTTPException(422, str(exc)[:400]) from exc

    @router.post("/api/git-cases/projects/{job_id}/preview")
    async def preview_upload(job_id: JobId, body: UploadCases):
        return await publish(job_id, body, preview=True)

    @router.post("/api/git-cases/projects/{job_id}/upload")
    async def upload(job_id: JobId, body: UploadCases):
        return await publish(job_id, body, preview=False)

    @router.post("/api/git-cases/projects/{job_id}/restore")
    async def restore(job_id: JobId, body: RestoreOptions | None = None):
        manager = get_manager()

        async def restore_task():
            async with restoring:
                settings = repository_settings()
                root = manager.job_dir(job_id).parent
                root.mkdir(parents=True, exist_ok=True)
                with TemporaryDirectory(prefix=".git-restore-", dir=root) as temporary:
                    folder = Path(temporary)
                    project, definitions, revision = await asyncio.to_thread(fetch_project, settings, job_id, folder)
                    origin = {"url": settings.url, "branch": settings.branch, "project": settings.project,
                              "source_job_id": job_id, "revision": revision}
                    archived = None
                    if body and body.use_archived_environment:
                        if not project.environment:
                            raise ValueError("这个归档未记录原验证环境")
                        archived = project.environment
                        origin["use_archived_environment"] = True
                    local = reproduction_options(load_settings(), archived)
                    model_source = await asyncio.to_thread(validate_sources, project, definitions, folder)
                    restored, created = await manager.restore_case_archive(
                        project, definitions, folder, origin, model_source, local)
                    return {"job_id": restored, "created": created, "case_count": len(definitions)}

        # A disconnected browser must not interrupt database and source installation halfway through.
        operation = asyncio.create_task(restore_task())
        try:
            return await asyncio.shield(operation)
        except asyncio.CancelledError:
            await asyncio.gather(operation, return_exceptions=True)
            raise
        except KeyError as exc:
            raise HTTPException(404, "仓库中不存在该工程") from exc
        except (ValueError, OSError) as exc:
            raise HTTPException(422, str(exc)[:400]) from exc

    @router.post("/api/git-cases/jobs/{job_id}/run", status_code=202)
    async def run(job_id: JobId):
        try:
            get_manager().run_case_archive(job_id)
        except KeyError as exc:
            raise HTTPException(404, "任务不存在") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"message": "已启动恢复用例"}

    return router
