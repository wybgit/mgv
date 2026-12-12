"""Plan the original request and each selected scenario prompt."""

from __future__ import annotations

import asyncio
import json

from ..core.runner import Case, Job, JobManager
from ..llm.jsonl import extract_json
from ..harness.runtime import runtime
from ..dsl.contract import CaseContract, contract_key
from ..llm.prompts import CASE_CONTRACT_FORMAT, CASE_PLANNING_RULES, planner_prompt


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
        name = " ".join(str(item.get("name") or "验证用例").split())[:80] or "验证用例"
        intent = " ".join(str(item.get("intent") or prompt).split())[:300] or name
        contract = None
        if item.get("contract"):
            try:
                contract = CaseContract.model_validate(item["contract"]).model_dump(mode="json", exclude_none=True)
            except ValueError:
                pass  # The execution report records that the plan has no usable contract.
        candidates.append({
            "name": name,
            "intent": intent,
            "rebuild_prompt": prompt.strip(),
            "task": str(item.get("task") or "").strip()[:100],
            "gap": str(item.get("gap") or item.get("intent") or "").strip()[:300],
            "scenario": str(item.get("scenario") or "").strip()[:100],
            "contract": contract,
        })
    return candidates


def checked_candidates(answer, *args, **kwargs):
    from ..harness.agents import _admission
    items = parse_candidates(answer, *args, **kwargs)
    for item in items:
        spec = item.get("contract")
        if spec:
            declared = {t["name"] for t in spec["inputs"] + spec["initializers"]}
            declared.update(name for node in spec["nodes"] for name in node["outputs"])
            # Legacy manual plans can constrain a subset of tensors. They are checked against the built model.
            if all(not name or name in declared for node in spec["nodes"] for name in node["inputs"]):
                _admission(spec)
    return items


async def run_plan(mgr: JobManager, job: Job, *, max_total: int | None = None) -> list[Case]:
    if job.options.get("use_knowledge_base") and "knowledge_selection" not in job.options:
        from .knowledge import match_test_points

        try:
            job.options["scenarios"] = await match_test_points(
                mgr, job.prompt, job.options.get("knowledge_candidates", []), job=job, context=job.options.get("soc", ""))
        except Exception as exc:
            job.options["knowledge_selection"] = "failed"
            mgr.store.emit(job.job_id, "stage.log",
                           {"line": f"知识库匹配失败，本次使用原始需求规划：{exc}", "level": "warn"}, stage="plan")
        else:
            chosen = job.options["scenarios"]
            job.options["knowledge_selection"] = "matched" if chosen else "no_match"
            note = "、".join(f"{item['name']}（测试点 {','.join(map(str, item['selected_points']))}）" for item in chosen)
            mgr.store.emit(job.job_id, "stage.log", {"line": "AI 选用的测试点：" + (note or "无适用测试点"),
                                                     "level": "info"}, stage="plan")
        mgr.store.emit(job.job_id, "job.knowledge.selected", {
            "status": job.options["knowledge_selection"], "scenarios": job.options["scenarios"],
        })
        mgr._persist_job(job)

    if job.options.get("mode") == "full_auto":
        from ..harness.agents import run_agent_plan

        return await run_agent_plan(mgr, job, max_total or 8)

    async def plan_group(requirement: str, scenario: str, label: str, limit: int):
        mgr.store.emit(job.job_id, "stage.log", {"line": label, "level": "info"}, stage="plan")
        messages = planner_prompt(requirement, limit)

        async def request():
            async with mgr.pools.llm:
                return await asyncio.wait_for(runtime(mgr, job).chat(
                    messages, temperature=0.1, structured=True,
                    on_delta=lambda kind, text: mgr.store.emit(
                        job.job_id, "llm.delta", {"kind": kind, "text": text}, stage="plan"),
                ), timeout=120)

        try:
            answer = await request()
            try:
                candidates = checked_candidates(answer, limit, fallback_prompt=requirement)
            except ValueError as exc:
                mgr.store.emit(job.job_id, "stage.log", {
                    "line": f"{label}规划响应不完整，正在重试一次", "level": "warn",
                }, stage="plan")
                messages.append({"role": "user", "content": f"修正规格错误 {str(exc)[:400]}。返回完整且紧凑的 JSON，保留结构化规格，重复常量用标量。"})
                answer = await request()
                candidates = checked_candidates(answer, limit, fallback_prompt=requirement)
            if candidates:
                return candidates
            if scenario and extract_json(answer).get("cases") == []:
                mgr.store.emit(job.job_id, "stage.log",
                               {"line": f"{label} 与本次需求的固定约束不兼容，未生成用例。", "level": "warn"},
                               stage="plan")
                return []
        except Exception as exc:
            mgr.store.emit(job.job_id, "stage.log",
                           {"line": f"{label}规划失败，使用原始描述生成用例：{exc}", "level": "warn"},
                           stage="plan")
        return [{"name": "整体验证", "intent": label, "rebuild_prompt": requirement,
                 "task": scenario or "整体验证"}]

    initial = job.prompt
    if job.options.get("continuous"):
        initial += (
            "\n这是持续泛化的首轮。若用户区分首轮与后续轮次，严格按首轮要求安排基线，"
            "把明确指定给后续轮次的参数变化留待增量规划。"
        )
    scenarios = job.options.get("scenarios", [])
    reserved = len(scenarios)
    if job.options.get("use_knowledge_base"):
        reserved = sum(len(item["prompts"]) for item in scenarios)
        if max_total is not None:
            max_total = max(max_total, reserved + 1)
    baseline_limit = 8 if max_total is None else min(8, max(1, max_total - reserved))
    primary = []
    additional = []
    for scenario in scenarios:
        name = scenario["name"]
        points = scenario.get("selected_points") or range(1, len(scenario["prompts"]) + 1)
        for position, (index, prompt) in enumerate(zip(points, scenario["prompts"])):
            requirement = (
                f"任务原始需求：{job.prompt}\n"
                f"测试知识库：{scenario.get('category', '自定义')} / {name}（v{scenario.get('version', 1)}）\n"
                f"子场景测试点：{prompt}\n"
                "只补充原需求允许的变化，不改固定输入、拓扑或参数。"
                "如果子场景与需求不兼容，返回空 cases 数组。"
            )
            if scenario.get("operators"):
                requirement += "\n该测试点适用的算子（保留原任务完整拓扑）：" + "、".join(scenario["operators"])
            if scenario.get("expected"):
                requirement += "\n预期检查项：" + scenario["expected"]
            if scenario.get("source"):
                requirement += "\n知识来源（用于追溯）：" + scenario["source"]
            (primary if position == 0 else additional).append((name, f"{name} · 测试点 {index}", requirement, 1))
    batches = [("", "原始需求", initial, baseline_limit), *primary, *additional]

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
                contract=item.get("contract"),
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
        from ..harness.case_coverage import case_coverage

        context["executed_coverage"] = case_coverage(job.cases)
        context["recent_results"] = [
            {"name": case.name, "status": case.status,
             "failures": [{"stage": stage, "triage": info.get("triage"), "error": (info.get("error") or "")[:300]}
                          for stage, info in case.stages.items() if info.get("status") == "failed"]}
            for case in recent
        ]
    if job.options.get("mode") == "full_auto":
        from ..harness.agents import run_agent_plan
        planned = await run_agent_plan(mgr, job, 8, supplement=context)
        return [{"name": c.name, "task": c.task, "scenario": c.scenario, "intent": c.intent,
                 "rebuild_prompt": c.rebuild_prompt, "contract": c.contract, "gap": c.intent} for c in planned]
    async with mgr.pools.llm:
        answer = await asyncio.wait_for(runtime(mgr, job).chat([
            {"role": "system", "content": (
                "根据用户新描述、原始需求、已选测试场景和已有用例设计增量用例。"
                "优先覆盖新描述；按适用的场景 Prompt 具体化参数，不能引入用户未要求的额外算子。"
                "只追加尚未覆盖的配置；相同拓扑、参数、输入输出与类型视为重复。"
                "若提供 executed_coverage，按实际执行结果优先挑选尚未验证且符合原始约束的候选组合。"
                "potential_gaps 来自观测取值的交叉，需先核对算子约束、用户允许的参数范围和可执行性。"
                "已有失败用例可通过原用例重跑，增量用例仅在能区分问题时使用相邻合法变体。"
                "已有覆盖时返回空数组。scenario 只能填 scenarios 中的场景名称，无法归类时填空字符串。"
                + CASE_PLANNING_RULES + CASE_CONTRACT_FORMAT +
                '只输出 JSON：{"cases":[{"name":"用例名","task":"子任务分组",'
                '"scenario":"场景名称或空字符串","intent":"验证意图","gap":"新增覆盖差异",'
                '"rebuild_prompt":"独立、完整的生成规格","contract":{}}]}。最多 8 条。'
            )},
            {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
        ], temperature=0.1, structured=True), timeout=120)
    seen = {" ".join((c.rebuild_prompt or c.intent).split()).casefold() for c in job.cases}
    seen_contracts = {contract_key(c.contract) for c in job.cases
                      if c.stages.get("onnx_build", {}).get("status") == "passed"}
    scenario_names = {scenario["name"] for scenario in context["scenarios"]}
    candidates = []
    for item in checked_candidates(answer):
        if item["scenario"] not in scenario_names:
            item["scenario"] = ""
        key = " ".join(item["rebuild_prompt"].split()).casefold()
        spec_key = contract_key(item.get("contract"))
        if key not in seen and (spec_key is None or spec_key not in seen_contracts):
            candidates.append(item)
            seen.add(key)
            if spec_key:
                seen_contracts.add(spec_key)
    return candidates
