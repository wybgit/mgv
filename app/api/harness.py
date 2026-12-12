"""Review and execute structured ATC Conv campaigns."""
from __future__ import annotations

import asyncio
import json
from uuid import uuid4
from typing import Annotated, Callable, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from .jobs import JobOptions
from .. import config
from ..core.runner import JobManager
from ..harness.campaign import CampaignConfig
from ..harness.probe import (RECIPES, Recipe, Target, baseline_evidence, load_probe_records,
                             load_probes, probe_backend, probe_evidence)
from ..harness.prompt import intent_messages, parse_intent
from ..harness.spec import ConvCase, ConvSweep, enumerate_cases
from ..llm.client import LLMError
from ..scenarios import list_scenarios, scenario_matches, select_scenarios
from ..stages.knowledge import match_test_points
from ..tools.mindcmd_adapter import validate_image


Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12000)]


PlanId = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]
PAIR = ("Hi3519DV500", "Hi3516CV610")


class PlanBody(BaseModel):
    description: Description
    session_id: PlanId | None = None
    target: Target | None = None
    paired: bool = False
    targets: list[Target] | None = Field(default=None, min_length=2)
    scenario_ids: list[str] = Field(default_factory=list, max_length=8)
    use_knowledge_base: bool = False
    activation: Literal["Relu"] | None = None
    image: str | None = None


class ExtendBody(BaseModel):
    sweep: ConvSweep
    max_cases: int = Field(ge=1, le=128)


class ProbeBody(BaseModel):
    target: Target
    image: str | None = None
    recipe: Recipe = "conv"


class ProbeMatrixBody(BaseModel):
    target: Target
    image: str | None = None
    recipes: list[Recipe] = Field(min_length=1, max_length=len(RECIPES))
    refresh: bool = False


class HarnessOptions(JobOptions):
    do_atc: bool = False
    do_funcsim: bool = False
    do_analyze: bool = True
    retry_budget: int = 0


class RunBody(BaseModel):
    description: Description
    campaign: CampaignConfig
    options: HarnessOptions = Field(default_factory=HarnessOptions)
    image: str | None = None
    plan_id: PlanId | None = None
    paired: bool = False
    targets: list[Target] | None = Field(default=None, min_length=2)


def _read_plan(plan_id):
    path = config.DATA_DIR / "harness-plans" / (plan_id + ".json")
    if not path.is_file():
        raise HTTPException(404, "规划会话不存在")
    return json.loads(path.read_text("utf-8"))


def _targets(body):
    return body.targets or (list(PAIR) if body.paired else [])


def _plan_targets(saved):
    return saved.get("targets") or (list(PAIR) if saved.get("paired") else [])


def create_harness_router(get_manager: Callable[[], JobManager]) -> APIRouter:
    router = APIRouter()

    @router.get("/api/harness/platforms")
    async def platforms():
        return sorted(config.load_settings()["npu"]["profiles"], key=lambda soc: soc != PAIR[0])

    @router.post("/api/harness/plan")
    async def plan(body: PlanBody):
        manager = get_manager()
        plan_id = body.session_id or uuid4().hex
        saved = _read_plan(plan_id) if body.session_id else None
        target = saved["target"] if saved else body.target
        targets = _plan_targets(saved) if saved else _targets(body)
        if targets and (target or (not saved and body.image)):
            raise HTTPException(422, "多平台规划使用各自的镜像档案")
        images = saved.get("images", {}) if saved else {}
        activation = saved.get("activation") if saved else body.activation
        image = saved.get("image") if saved else body.image
        operators = ("Conv", "Relu") if activation else ("Conv",)
        if saved:
            messages = saved["messages"]
            description = saved["description"]
            scenarios = saved["scenarios"]
            excluded = saved["excluded_scenarios"]
            knowledge_status = saved.get("knowledge_status")
            if len(messages) >= 17:
                raise HTTPException(422, "澄清轮次已达到上限，请汇总后开始新的规划")
            messages.append({"role": "user", "content": body.description})
        else:
            try:
                requested = list_scenarios() if body.use_knowledge_base else select_scenarios(body.scenario_ids)
                profiles = config.load_settings()["npu"]["profiles"]
                selected = targets or ([target] if target else [])
                if len(set(selected)) != len(selected) or any(soc not in profiles for soc in selected):
                    raise ValueError("执行平台重复或缺少验证档案")
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            # A version-scoped scenario needs evidence for the actual image ID, including custom images.
            if target:
                try:
                    image = validate_image(image or profiles[target]["image"])
                except ValueError as exc:
                    raise HTTPException(422, str(exc)) from exc
            if targets:
                try:
                    images = {soc: validate_image(profiles[soc]["image"]) for soc in targets}
                except ValueError as exc:
                    raise HTTPException(422, str(exc)) from exc
            backends = images if targets else {target: image}
            proofs = {
                soc: await baseline_evidence(soc, label) if soc and any(item.get("toolkits") for item in requested) else {}
                for soc, label in backends.items()
            }
            scenarios = [item for item in requested if all(
                scenario_matches(item, target=soc, operators=operators, toolkits=proof.get("atc_toolkits", []), conv_harness=True)
                for soc, proof in proofs.items())]
            description = body.description
            excluded = [] if body.use_knowledge_base else [item["name"] for item in requested if item not in scenarios]
            knowledge_status = None
            if body.use_knowledge_base:
                context = "固定 Conv 规格，仅使用静态 NCHW、FP32 和本规划支持的卷积参数。"
                try:
                    scenarios = await match_test_points(manager, description, scenarios, context=context)
                    knowledge_status = "matched" if scenarios else "no_match"
                except Exception:
                    scenarios = []
                    knowledge_status = "failed"
            messages = intent_messages(description, activation=activation)
            if scenarios:
                references = [{"name": item["name"], "category": item.get("category"), "version": item["version"], "prompts": item["prompts"],
                               "expected": item.get("expected")} for item in scenarios]
                messages[0]["content"] += ("\n以下为本次规划采用的知识库测试点。场景只能补充用户已允许的变化项，"
                                           "不得改变固定参数或替用户确认不明确的分辨率。"
                                           "用户已明确给出 UHD、DCI 或完整高宽时，不因参考场景再次要求确认。\n"
                                           + json.dumps(references, ensure_ascii=False))

        async def request():
            async with manager.pools.llm:
                return await manager.llm.chat(messages, temperature=0.1, structured=True)

        try:
            result = parse_intent(await asyncio.wait_for(request(), timeout=120))
        except asyncio.TimeoutError as exc:
            raise HTTPException(504, "测试意图规划在 120 秒内未完成") from exc
        except (LLMError, ValueError) as exc:
            raise HTTPException(502, f"测试意图规划失败：{str(exc)[:300]}") from exc

        response = result.model_dump(mode="json")
        if result.sweep is not None:
            try:
                candidates = await asyncio.to_thread(enumerate_cases, result.sweep, activation)
                response["legal_cases"] = len(candidates)
            except ValueError as exc:
                response = {"sweep": None, "clarifications": [str(exc)]}
        messages.append({"role": "assistant", "content": json.dumps(response, ensure_ascii=False)})
        public = {**response, "description": description, "session_id": plan_id, "target": target,
                  "activation": activation, "image": image,
                  "scenarios": scenarios, "excluded_scenarios": excluded, "knowledge_status": knowledge_status}
        if targets:
            public.update(paired=len(targets) == 2, targets=targets, images=images)
        datum = config.DATA_DIR / "harness-plans" / (plan_id + ".json")
        if saved and _read_plan(plan_id)["revision"] != saved["revision"]:
            raise HTTPException(409, "规划会话已收到更新，请重试")
        config.write_json(datum, {**public, "messages": messages,
                                "revision": (saved["revision"] if saved else 0) + 1})
        return public

    @router.get("/api/harness/probes")
    async def probes():
        return load_probes()

    @router.post("/api/harness/probes")
    async def probe(body: ProbeBody):
        try:
            if body.target not in config.load_settings()["npu"]["profiles"]:
                raise ValueError("执行平台缺少验证档案")
            return await probe_backend(get_manager(), body.target, body.image, refresh=True, recipe=body.recipe)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.get("/api/harness/capabilities")
    async def capability_matrix():
        return {"recipes": RECIPES, "records": load_probe_records()}

    @router.post("/api/harness/capabilities")
    async def run_capability_matrix(body: ProbeMatrixBody):
        manager = get_manager()
        try:
            if body.target not in config.load_settings()["npu"]["profiles"]:
                raise ValueError("执行平台缺少验证档案")
            results = await asyncio.gather(*(probe_backend(manager, body.target, body.image, recipe=recipe,
                                                           refresh=body.refresh) for recipe in dict.fromkeys(body.recipes)))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"results": results}

    @router.post("/api/harness/run", status_code=202)
    async def run(body: RunBody):
        campaign = body.campaign
        options = body.options.model_dump()
        targets = _targets(body)
        try:
            reviewed = None
            if body.plan_id:
                reviewed = _read_plan(body.plan_id)
                if (reviewed["sweep"] != campaign.sweep.model_dump(mode="json")
                        or reviewed["target"] != campaign.target or reviewed.get("activation") != campaign.activation
                        or set(_plan_targets(reviewed)) != set(targets) or len(set(targets)) != len(targets)):
                    raise ValueError("执行范围或目标已变化，请重新确认规划")
                if reviewed.get("image") is not None:
                    if body.image is not None and validate_image(body.image) != reviewed["image"]:
                        raise ValueError("执行镜像已变化，请重新确认规划")
                    options["docker_image"] = reviewed["image"]
                options["scenarios"] = reviewed["scenarios"]
                options["plan_id"] = body.plan_id
            if options["do_atc"] and not (campaign.target or targets):
                raise ValueError("真实 ATC 执行需指定平台")
            if not options["do_golden"]:
                raise ValueError("泛化 Harness 需要执行 Golden 参考推理")
            await asyncio.to_thread(enumerate_cases, campaign.sweep, campaign.activation)
            if targets:
                if reviewed is None or campaign.target or body.image or not options["do_atc"] or not options["do_funcsim"]:
                    raise ValueError("多平台执行需要已确认的多平台规划、ATC 转换与仿真")
                manager = get_manager()
                profiles = config.load_settings()["npu"]["profiles"]
                targets = _plan_targets(reviewed)
                if any(soc not in profiles for soc in targets):
                    raise ValueError("执行平台档案已变化，请重新规划")
                evidence = await asyncio.gather(*(probe_backend(manager, soc, reviewed["images"][soc]) for soc in targets))
                group = uuid4().hex
                queued = []
                for soc, result in zip(targets, evidence):
                    if not result["ok"]:
                        raise ValueError(f"{soc} 平台预检失败：{result['error']}")
                    if any(not scenario_matches(item, target=soc,
                                                operators=("Conv", "Relu") if campaign.activation else ("Conv",),
                                                toolkits=result.get("atc_toolkits", ()), conv_harness=True)
                           for item in options["scenarios"]):
                        raise ValueError(f"{soc} 实际工具版本与已确认场景不匹配，请重新规划")
                    queued.append((soc, {**options, "soc": soc, "harness_pair": group, "harness_targets": targets,
                        "docker_image": result["image"], "docker_image_id": result["image_id"],
                        "backend_probe": result, "backend_capabilities": probe_evidence(soc, result["image_id"]),
                        "precision": options["precision"] if options["precision"] is not None else profiles[soc].get("precision", {})}))
                paired_jobs = {soc: await manager.submit_harness(reviewed["description"],
                               {**campaign.model_dump(mode="json"), "target": soc}, opts) for soc, opts in queued}
                first = paired_jobs[targets[0]]
                return {"job_id": first, "jobs": paired_jobs, "overview": f"/jobs/{first}/overview"}
            if campaign.target:
                options["soc"] = campaign.target
            if body.image is not None:
                options["docker_image"] = validate_image(body.image)
            if options["do_atc"]:
                profile = config.load_settings()["npu"]["profiles"].get(campaign.target)
                if profile is None:
                    raise ValueError("执行平台缺少验证档案")
                result = await probe_backend(get_manager(), campaign.target, options.get("docker_image"))
                if not result["ok"]:
                    raise ValueError(f"平台预检失败：{result['error']}")
                options.update(docker_image=result["image"], docker_image_id=result["image_id"],
                               backend_probe=result,
                               backend_capabilities=probe_evidence(campaign.target, result["image_id"]))
                if any(not scenario_matches(item, target=campaign.target,
                                            operators=("Conv", "Relu") if campaign.activation else ("Conv",),
                                            toolkits=result.get("atc_toolkits", ()), conv_harness=True)
                       for item in options.get("scenarios", [])):
                    raise ValueError("执行镜像或实际工具版本与已确认场景不匹配，请重新规划")
                if options["precision"] is None:
                    options["precision"] = profile.get("precision", {})
            job_id = await get_manager().submit_harness(
                body.description, campaign.model_dump(mode="json"), options)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return {"job_id": job_id, "overview": f"/jobs/{job_id}/overview"}

    @router.post("/api/harness/{job_id}/stop-after-round", status_code=202)
    async def stop_after_round(job_id: str):
        try:
            get_manager().stop_after_harness_round(job_id)
        except KeyError as exc:
            raise HTTPException(404, "任务不存在") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"job_id": job_id}

    @router.get("/api/harness/{job_id}/comparison")
    async def comparison(job_id: str):
        manager = get_manager()
        job = manager.jobs.get(job_id)
        group = job.options.get("harness_pair") if job else None
        if not group:
            raise HTTPException(404, "双平台任务不存在")
        platforms = {}
        rows = {}
        artifacts = []
        for sibling in manager.jobs.values():
            if sibling.options.get("harness_pair") != group:
                continue
            soc = sibling.options["soc"]
            platforms[soc] = {"job_id": sibling.job_id, "status": sibling.status,
                              "image": sibling.options["docker_image"],
                              "image_id": sibling.options["docker_image_id"]}
            for case in sibling.cases:
                if not case.harness_spec:
                    continue
                spec = ConvCase(**case.harness_spec)
                stage = next((name for name, info in case.stages.items() if info.get("status") == "failed"), None)
                result = {"status": case.status, "failed_stage": stage, "attempt": case.attempt,
                          "case_id": case.case_id, "job_id": sibling.job_id,
                          "compare": case.stages.get("compare", {}).get("summary")}
                rows.setdefault(spec.key, {"name": spec.description, "results": {}})["results"][soc] = result
                if case.status in {"passed", "failed"}:
                    artifacts.append((result, manager.case_dir(sibling, case) / "harness-evidence.json"))

        def attach_evidence():
            for result, path in artifacts:
                try:
                    evidence = json.loads(path.read_text("utf-8"))
                except (OSError, ValueError):
                    continue
                result.update(model_sha256=evidence.get("model_sha256"),
                              inputs_sha256=evidence.get("inputs_sha256"),
                              observed_soc=evidence.get("target_evidence", {}).get("observed_soc"))

        await asyncio.to_thread(attach_evidence)
        return {"targets": job.options.get("harness_targets", PAIR), "platforms": platforms, "rows": list(rows.values())}

    @router.get("/api/harness/{job_id}/remaining")
    async def remaining(job_id: str):
        manager = get_manager()
        job = manager.jobs.get(job_id)
        if not job or not job.options.get("harness"):
            raise HTTPException(404, "泛化任务不存在")
        planned = {ConvCase(**case.harness_spec).key for case in job.cases if case.harness_spec}
        candidates = await asyncio.to_thread(manager._harness_candidates, job)
        missing = [case.description for case in candidates if case.key not in planned]
        return {"legal_cases": len(candidates), "remaining": len(missing), "preview": missing[:12]}

    @router.post("/api/harness/{job_id}/extend", status_code=202)
    async def extend(job_id: str, body: ExtendBody):
        try:
            await get_manager().extend_harness(job_id, body.sweep, body.max_cases)
        except KeyError as exc:
            raise HTTPException(404, "任务不存在") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"job_id": job_id}

    @router.post("/api/harness/{job_id}/resume", status_code=202)
    async def resume(job_id: str):
        manager = get_manager()
        if job_id not in manager.jobs:
            raise HTTPException(404, "任务不存在")
        ok, message = await manager.resume_harness(job_id)
        if not ok:
            raise HTTPException(409, message)
        return {"job_id": job_id, "message": message}

    return router
