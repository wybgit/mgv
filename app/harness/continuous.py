"""Repeated natural-language planning with per-attempt retention."""

from __future__ import annotations

import asyncio
import json

from ..config import write_json
from ..core.runner import Case, JobCancelled
from ..llm.client import LLMError
from ..stages.plan import plan_supplement, run_plan
from .case_coverage import case_coverage
from .agents import PlanRejected
from .campaign import _sha256

EVIDENCE_NAME = "continuous-evidence.json"
SUSPECTED = {"atc_conversion_error", "simulation_error", "precision_error"}


def _record_attempt(manager, job, case):
    directory = manager.case_dir(job, case)
    if not directory.is_dir():
        return
    evidence_path = directory / EVIDENCE_NAME
    if evidence_path.is_file():
        return
    model = directory / "onnx_build" / "model.onnx"
    target = directory / "npu" / "target.json"
    evidence = {
        "case_id": case.case_id, "round": case.harness_round, "attempt": case.attempt,
        "status": case.status, "intent": case.intent, "prompt": case.rebuild_prompt,
        "requested_soc": job.options["soc"], "image_id": job.options.get("docker_image_id"),
        "target_evidence": json.loads(target.read_text("utf-8")) if target.is_file() else None,
        "model_sha256": _sha256(model) if model.is_file() else None,
        "stages": case.stages,
        "suspected_tool_failure": any(info.get("triage") in SUSPECTED for info in case.stages.values()),
        "retention": "all",
    }
    precision_path = directory / "compare" / "report.json"
    if precision_path.is_file():
        evidence["precision"] = json.loads(precision_path.read_text("utf-8"))
    write_json(evidence_path, evidence)


async def _retain(manager, job, case):
    try:
        await asyncio.to_thread(_record_attempt, manager, job, case)
    except (OSError, ValueError) as exc:
        manager.store.emit(job.job_id, "stage.log", {
            "line": f"执行记录写入失败：{exc}", "level": "warn",
        }, case_id=case.case_id, stage="generate")


async def run_continuous_case(manager, job, case):
    await manager._run_case(job, case)
    if case.status in {"passed", "failed"}:
        task = asyncio.create_task(_retain(manager, job, case))
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            await task
            raise


async def run_continuous(manager, job):
    progress = job.harness_progress

    def publish(**fields):
        progress.update(fields)
        manager.store.emit(job.job_id, "harness.progress", dict(progress))
        manager._persist_job(job)

    async def finish_round(number, batch):
        if not job.token.cancelled:
            await asyncio.gather(*(run_continuous_case(manager, job, case) for case in batch
                                   if case.status not in {"passed", "failed"}))
        if job.token.cancelled:
            return
        suspicious = [case for case in batch if case.status == "failed" and any(
            info.get("triage") in SUSPECTED for info in case.stages.values())]
        if suspicious and job.options.get("do_analyze"):
            await manager._stage_analyze(job, cases=suspicious, round_number=number)
            if job.analysis_status == "passed":
                publish(last_analysis_round=number)
        previous = progress.get("executed_coverage")
        if previous is None:
            previous = case_coverage(case for case in job.cases if case.harness_round != number)
        coverage = case_coverage(job.cases)
        publish(active_round=None, rounds_completed=number, executed_coverage=coverage,
                latest_round={"new_models": max(0, coverage["unique_models"] - previous["unique_models"]),
                              "failed": sum(case.status == "failed" for case in batch),
                              "passed": sum(case.status == "passed" for case in batch)})

    number = max((case.harness_round or 0 for case in job.cases), default=0)
    if number > (progress.get("rounds_completed") or 0):
        batch = [case for case in job.cases if case.harness_round == number]
        for case in batch:
            if case.status in {"passed", "failed"}:
                await _retain(manager, job, case)
            elif case.status in {"running", "interrupted"}:
                manager._restart_case(job, case)
        await finish_round(number, batch)

    used = {case.name.casefold() for case in job.cases}
    seq = max((case.seq for case in job.cases), default=-1) + 1

    async def plan_round():
        if number == 0:
            initial = await run_plan(manager, job, max_total=max(8, len(job.options.get("scenarios", [])) + 1))
            return [{"name": case.name, "intent": case.intent, "scenario": case.scenario, "task": case.task,
                     "rebuild_prompt": case.rebuild_prompt, "contract": case.contract} for case in initial]
        return await plan_supplement(manager, job, (
            f"持续泛化第 {number + 1} 轮。遵守原始要求和已选场景，优先补充未测组合。"
            "根据近期结果选择有区分度的新用例，保留固定约束，避免重复规格。"
        ), continuous=True)

    async def between_rounds(work):
        try:
            return await job.token.run(job.inter_round_stop.run(work))
        except JobCancelled:
            if job.token.cancelled:
                raise
            return None

    publish(active_round=None, stop_reason=None)
    limit = job.options.get("batch_limit")
    while not job.token.cancelled:
        if limit and number >= limit:
            break
        if progress.get("stop_after_round"):
            break
        if job.status == "paused":
            await job.token.run(asyncio.sleep(.25))
            continue
        manager.store.emit(job.job_id, "stage.started", {"stage": "plan"})
        try:
            candidates = await between_rounds(plan_round())
        except JobCancelled:
            manager._emit_stopped_stage(job, "plan", "cancelled")
            raise
        except (LLMError, RuntimeError, ValueError, TimeoutError) as exc:
            manager.store.emit(job.job_id, "stage.failed", {
                "stage": "plan", "error": str(exc)[:500],
            }, stage="plan")
            if limit or isinstance(exc, PlanRejected):
                publish(active_round=None, stop_reason="planning_failed", waiting_reason=str(exc)[:300])
                raise
            publish(waiting_reason=f"规划暂未完成，稍后重试 · {str(exc)[:180]}")
            await between_rounds(asyncio.sleep(10))
            continue

        if job.harness_progress.get("stop_after_round"):
            if candidates is None:
                manager._emit_stopped_stage(job, "plan", "cancelled")
            break
        manager.store.emit(job.job_id, "stage.completed", {"stage": "plan", "summary": {"cases": len(candidates)}})
        if not candidates:
            if limit:
                publish(active_round=None, stop_reason="no_new_cases", waiting_reason=None)
                return
            publish(waiting_reason="本轮没有新的组合，稍后继续规划")
            await between_rounds(asyncio.sleep(10))
            continue
        batch = []
        number += 1
        for item in candidates:
            scenario = item["scenario"]
            base = f"{scenario} · {item['name']}" if scenario else item["name"]
            case = Case(case_id=f"{job.job_id}-c{seq}", job_id=job.job_id, seq=seq,
                        name=manager._unique_name(base, used), intent=item["intent"],
                        task=item["task"] or item["name"], scenario=scenario,
                        rebuild_prompt=item["rebuild_prompt"], harness_round=number, contract=item.get("contract"))
            seq += 1
            batch.append(case)
            job.cases.append(case)
            manager._emit_case_created(case)
        publish(active_round=number, waiting_reason=None)
        await finish_round(number, batch)

    progress.pop("stop_after_round", None)
    publish(active_round=None, waiting_reason=None,
            stop_reason="cancelled" if job.token.cancelled else "max_rounds" if limit and number >= limit else "stop_after_round")
