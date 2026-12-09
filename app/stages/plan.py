"""Plan the original request and each selected scenario prompt."""

from __future__ import annotations

import asyncio
import json

from ..core.runner import Case, Job, JobManager
from ..llm.jsonl import extract_json
from ..llm.prompts import CASE_PLANNING_RULES, planner_prompt


def parse_candidates(answer: str, limit: int = 8, *, fallback_prompt: str = "") -> list[dict]:
    cases = extract_json(answer).get("cases")
    if not isinstance(cases, list):
        raise ValueError("规划结果缺少用例列表")
    candidates = []
    for item in cases[:limit]:
        if not isinstance(item, dict):
            continue
        prompt = item.get("rebuild_prompt")
        if not prompt and fallback_prompt:
            prompt = item.get("intent") or item.get("name") or fallback_prompt
        if not isinstance(prompt, str) or not prompt.strip():
            continue
        candidates.append({
            "name": str(item.get("name") or "验证用例").strip()[:80] or "验证用例",
            "intent": str(item.get("intent") or prompt).strip()[:300],
            "rebuild_prompt": prompt.strip(),
            "task": str(item.get("task") or "").strip()[:100],
            "gap": str(item.get("gap") or item.get("intent") or "").strip()[:300],
            "scenario": str(item.get("scenario") or "").strip()[:100],
        })
    return candidates


async def run_plan(mgr: JobManager, job: Job, *, max_total: int | None = None) -> list[Case]:
    async def plan_group(requirement: str, scenario: str, label: str, limit: int):
        mgr.store.emit(job.job_id, "stage.log", {"line": label, "level": "info"}, stage="plan")
        try:
            async with mgr.pools.llm:
                answer = await asyncio.wait_for(mgr.llm.chat(
                    planner_prompt(requirement, limit), temperature=0.1, structured=True,
                    on_delta=lambda kind, text: mgr.store.emit(
                        job.job_id, "llm.delta", {"kind": kind, "text": text}, stage="plan"),
                ), timeout=120)
            candidates = parse_candidates(answer, limit, fallback_prompt=requirement)
            if candidates:
                return candidates
        except Exception as exc:
            mgr.store.emit(job.job_id, "stage.log",
                           {"line": f"{label}规划失败，使用原始描述生成用例：{exc}", "level": "warn"},
                           stage="plan")
        return [{"name": "整体验证", "intent": label, "rebuild_prompt": requirement,
                 "task": scenario or "整体验证"}]

    batches = [("", "原始需求", job.prompt, 8)]
    for scenario in job.options.get("scenarios", []):
        name = scenario["name"]
        for index, prompt in enumerate(scenario["prompts"], 1):
            batches.append((name, f"{name} · Prompt {index}",
                            f"任务原始需求：{job.prompt}\n测试场景：{name}\n场景要求：{prompt}", 1))

    cases = []
    for scenario, label, requirement, limit in batches:
        if job.token.cancelled:
            break
        if max_total is not None:
            limit = min(limit, max_total - len(cases))
            if limit <= 0:
                break
        for item in await plan_group(requirement, scenario, label, limit):
            seq = len(cases)
            cases.append(Case(
                case_id=f"{job.job_id}-c{seq}", job_id=job.job_id, seq=seq,
                name=item["name"], intent=item["intent"], scenario=scenario,
                task=item["task"] or scenario or item["name"],
                rebuild_prompt=(f"{requirement}\n具体用例：{item['rebuild_prompt']}"
                                if scenario and item["rebuild_prompt"] != requirement
                                else item["rebuild_prompt"]),
            ))
    return cases


async def plan_supplement(mgr: JobManager, job: Job, prompt: str, *, continuous: bool = False) -> list[dict]:
    recent = job.cases[-24:] if continuous else job.cases
    context = {
        "requirement": job.prompt, "scenarios": job.options.get("scenarios", []),
        "prompt": prompt,
        "existing": [{"name": c.name, "task": c.task, "scenario": c.scenario,
                      "intent": c.intent, "rebuild_prompt": c.rebuild_prompt} for c in recent],
    }
    if continuous:
        context["recent_results"] = [
            {"name": case.name, "status": case.status,
             "failures": [{"stage": stage, "triage": info.get("triage"), "error": (info.get("error") or "")[:300]}
                          for stage, info in case.stages.items() if info.get("status") == "failed"]}
            for case in recent
        ]
    async with mgr.pools.llm:
        answer = await asyncio.wait_for(mgr.llm.chat([
            {"role": "system", "content": (
                "根据用户新描述、原始需求、已选测试场景和已有用例设计增量用例。"
                "优先覆盖新描述；按适用的场景 Prompt 具体化参数，不能引入用户未要求的额外算子。"
                "只追加尚未覆盖的配置；相同拓扑、参数、输入输出与类型视为重复。"
                "已有覆盖时返回空数组。scenario 只能填 scenarios 中的场景名称，无法归类时填空字符串。"
                + CASE_PLANNING_RULES +
                '只输出 JSON：{"cases":[{"name":"用例名","task":"子任务分组",'
                '"scenario":"场景名称或空字符串","intent":"验证意图","gap":"新增覆盖差异",'
                '"rebuild_prompt":"独立、完整的生成规格"}]}。最多 8 条。'
            )},
            {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
        ], temperature=0.1, structured=True), timeout=120)
    seen = {" ".join((c.rebuild_prompt or c.intent).split()).casefold() for c in job.cases}
    scenario_names = {scenario["name"] for scenario in context["scenarios"]}
    candidates = []
    for item in parse_candidates(answer):
        if item["scenario"] not in scenario_names:
            item["scenario"] = ""
        key = " ".join(item["rebuild_prompt"].split()).casefold()
        if key not in seen:
            candidates.append(item)
            seen.add(key)
    return candidates
