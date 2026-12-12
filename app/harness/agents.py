"""Bounded planning and review for the full-auto task workflow."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import time
import uuid

from ..core.runner import Case
from ..llm.client import LLMError
from .runtime import runtime
from .batch import batch_policy, check_batch
from .admission import infer_contract
from ..dsl.contract import contract_key
from ..llm.jsonl import extract_json
from ..llm.prompts import planner_prompt


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}")
    try:
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def discussion(directory: Path) -> list[dict]:
    return [json.loads(path.read_text(encoding="utf-8"))
            for path in sorted((directory / "agent" / "messages").glob("*.json"))]


def _admission(contract: dict) -> None:
    if any(tensor.get("values") is not None or tensor.get("value_range") is not None for tensor in contract["outputs"]):
        raise ValueError("输出元素值属于推理检查，请写在 checks，输出规格只声明名称、形状和类型")
    initializers = {tensor["name"]: tensor for tensor in contract["initializers"]}
    sources = {tensor["name"]: tensor["shape"]
               for tensor in contract["inputs"] + contract["initializers"]}
    if len(sources) != len(contract["inputs"]) + len(contract["initializers"]):
        raise ValueError("输入或初始张量名称重复")
    for node in contract["nodes"]:
        inputs, outputs = node["inputs"], node["outputs"]
        if any(name and name not in sources for name in inputs):
            raise ValueError(f"{node['op']} 引用了未声明的张量")
        if any(not name or name in sources for name in outputs) or len(set(outputs)) != len(outputs):
            raise ValueError(f"{node['op']} 的输出名称重复或为空")
        if node["op"] == "Conv":
            group = node["attrs"].get("group", 1)
            if type(group) is not int or group < 1 or len(inputs) < 2 or not all(inputs[:2]):
                raise ValueError("Conv 必须声明输入、卷积核及合法分组")
            data, weights = (sources[name] for name in inputs[:2])
            if weights is not None and (len(weights) < 3 or weights[0] % group):
                raise ValueError("Conv 输出通道与 group 不兼容")
            if data is not None and (len(data) < 3 or (
                weights is not None and (len(data) != len(weights) or data[1] != weights[1] * group)
            )):
                raise ValueError("Conv 输入通道与权重、group 不匹配")
        if node["op"] == "Reshape":
            if len(inputs) != 2 or not all(inputs):
                raise ValueError("Reshape 须声明 data 和 shape 输入")
            shape = initializers.get(inputs[1])
            if shape is not None:
                values = shape.get("values")
                if shape["dtype"] != "INT64" or len(shape["shape"]) != 1:
                    expected = f"[{len(values)}]" if isinstance(values, list) else "[目标维数]"
                    raise ValueError(f"Reshape {inputs[1]} 必须是形状为 {expected} 的一维 INT64 张量")
                if isinstance(values, list) and len(values) != shape["shape"][0]:
                    raise ValueError(f"Reshape {inputs[1]} 的形状向量长度与声明不符")
        sources.update(dict.fromkeys(outputs))
    if any(tensor["name"] not in sources for tensor in contract["outputs"]):
        raise ValueError("存在未在图中生成的输出")

    try:
        infer_contract(contract)
    except Exception as exc:
        raise ValueError(f"图规格推导失败：{str(exc)[:500]}") from exc


class PlanRejected(ValueError):
    """No executable candidate within the discussion budget."""


async def run_agent_plan(manager, job, max_cases: int, *, supplement=None) -> list[Case]:
    from ..stages.plan import parse_candidates

    directory = manager.job_dir(job.job_id)
    existing = discussion(directory)
    sequence = len(existing)
    base_version = max((item["version"] for item in existing), default=0)
    batch = 1 + max((case.harness_round or 0 for case in job.cases), default=0)
    used = max((item["round"] for item in existing if item.get("batch", 1) == batch), default=0)
    if supplement and not job.options.get("continuous"):
        used = 0
    total_rounds = job.options.get("max_discussion_rounds", 3)
    if job.options.get("continuous") and used >= total_rounds:
        raise PlanRejected(f"第 {batch} 批已达到讨论上限，未获得可执行计划")
    force_discussion = job.options.get("force_discussion", False)
    client = runtime(manager, job)
    count, instruction = batch_policy(job.prompt, batch) if job.options.get("continuous") else (None, "")
    max_cases = min(max_cases, count or 8)

    def publish(role, phase, text, *, round_number=0, version=0, artifact=None):
        nonlocal sequence
        sequence += 1
        message = {"id": sequence, "batch": batch, "role": role, "phase": phase, "text": text,
                   "round": round_number, "version": version, "time": time.time(), "artifact": artifact}
        _write_json(directory / "agent" / "messages" / f"{sequence:06}.json", message)
        manager.store.emit(job.job_id, "agent.message", message, stage="plan")

    async def request(messages, validate):
        for attempt in range(2):
            try:
                async with manager.pools.llm:
                    call = client.chat(messages, temperature=0.1, structured=True)
                    return validate(extract_json(await asyncio.wait_for(call, timeout=100)))
            except (ValueError, asyncio.TimeoutError, LLMError) as exc:
                if attempt or (isinstance(exc, LLMError) and not exc.retryable):
                    raise ValueError(f"Agent 结构化请求失败：{str(exc) or '超时'}") from exc
                reason = str(exc)[:300] or "请求超时"
                manager.store.emit(job.job_id, "stage.log", {
                    "level": "warn", "line": f"第 {batch} 批模型请求重试，{reason}",
                }, stage="plan")
                messages = [*messages, {"role": "user", "content": f"重试，修正以下问题并仅返回完整 JSON。{reason}"}]

    def response(allowed, field, payload):
        text = payload.get("summary")
        if payload.get(field) not in allowed or not isinstance(text, str) or not text.strip():
            raise ValueError(f"结果缺少有效的 {field} 或 summary")
        return payload[field], text.strip()[:4000]

    def role_prompt(role, instructions, **context):
        return [{"role": "system", "content": role + "。返回 JSON 对象。" + instructions},
                {"role": "user", "content": json.dumps(context, ensure_ascii=False)}]

    context = {"requirement": job.prompt, "platform": job.options["soc"],
               "contract_rule": "仅在需求明确规定固定数值时填写 values。Reshape 的第二个输入为一维 INT64，"
                                "例如目标 [1,4,2,4] 使用 shape:[4]、values:[1,4,2,4]，目标 [1,4,8] 使用 shape:[3]。"
                                "固定缩放系数在 initializers 里声明为形状 [1] 的张量，values 写固定标量。"
                                "每条节点输入须对应运行时输入、已声明的初始张量或上游节点输出。"
                                "按范围采样的运行时输入和离线权重均填写 value_range，"
                                "请勿要求将它们改为固定 values。输出只声明名称、形状和类型，"
                                "数值预期写在 checks。审核时遵循以上字段分工。",
               "scenarios": [{"name": s["name"], "points": s["prompts"]}
                             for s in job.options.get("scenarios", [])]}
    if job.options.get("continuous"):
        context["batch"] = batch
        context["current_batch_only"] = instruction
        context["required_count"] = count
        context["batch_limit"] = job.options.get("batch_limit")
        context["batch_policy"] = "本次只生成当前批次，遵循指定的分批顺序，保留后续批次的变化。"
    if supplement:
        context["increment"] = {k: v for k, v in supplement.items() if k not in ("requirement", "scenarios")}
        context["instruction"] = "根据最新执行结果和覆盖缺口增量设计，保持用户约束，禁止重复已验证规格。"
    context["conv_rule"] = "Conv 权重 [C_out,C_in/group,kH,kW]，Relu 保持形状，检查每个输出。"
    complexity, rationale = await request(role_prompt(
        "你是模型验证主 Agent",
        '判断测试复杂度，输出 {"complexity":"simple 或 complex","summary":"判断理由"}。'
        "多算子级联、多个参数维度、平台差异或重要歧义用 complex；固定单算子用 simple。",
        **context), lambda p: response(("simple", "complex"), "complexity", p))
    if force_discussion:
        rationale += f"\n复杂度判断：{'复杂' if complexity == 'complex' else '简单'}。设置已强制开启 A/B 讨论。"
    publish("main", "intent", rationale)

    needs_discussion = force_discussion or complexity == "complex" or bool(used)
    rounds = range(used + 1, total_rounds + 1) if needs_discussion else (0,)
    feedback = next((entry["text"] for entry in reversed(existing)
                     if entry.get("batch", 1) == batch and entry["phase"] == "decision"), "")
    for number in rounds:
        version = base_version + (number - used if number else 1)
        if number:
            publish("main", "discussion_started", f"开始第 {number} 轮设计与审核。",
                    round_number=number, version=version)
        prompt = json.dumps({**context, "previous_feedback": feedback}, ensure_ascii=False)
        messages = planner_prompt(prompt, max_cases)
        messages[0]["content"] += (
            "\n你负责提出测试设计。给每条用例完整的 contract；"
            "顶层另加 summary 字符串，说明要验证的边界及本版修订。"
        )

        if job.options.get("continuous"):
            messages[0]["content"] += (
                f"此请求只处理第 {batch} 批。{instruction}。本批最多 {max_cases} 条。"
                "明确分批的需求优先于枚举全覆盖。不得提前生成其他批次的用例。"
            )

        def plan(payload):
            items = payload.get("cases")
            if not isinstance(items, list) or not 1 <= len(items) <= max_cases:
                raise ValueError("规划用例数量无效")
            candidates = parse_candidates(json.dumps(payload, ensure_ascii=False), max_cases)
            if len(candidates) != len(items) or any(not item["contract"] for item in candidates):
                raise ValueError("每条用例都需要有效的模型规格与生成说明")
            check_batch(candidates, count, instruction)
            return candidates, str(payload.get("summary") or "已提出结构化测试计划")[:4000]

        candidates, rationale = await request(messages, plan)
        artifact = f"agent/plan-v{version}.json"
        _write_json(directory / artifact, {"version": version, "cases": candidates})
        publish("designer" if number else "main", "proposal", rationale,
                round_number=number, version=version, artifact=artifact)
        errors = []
        seen = {contract_key(c.contract) for c in job.cases if c.stages.get("onnx_build", {}).get("status") == "passed"}
        for item in candidates:
            try:
                _admission(item["contract"])
                key = contract_key(item["contract"])
                if key in seen:
                    raise ValueError("与已有模型规格重复，请选择未覆盖的合法组合")
                seen.add(key)
            except ValueError as exc:
                errors.append(f"{item['name']}：{exc}")

        if number:
            review, comments = await request(role_prompt(
                "你是独立审核 Agent B",
                '逐条对照输入需求、场景和平台，检查遗漏及结构化规格。'
                '仅在会影响验证目的、固定约束或可执行性时返回 revise。未指定的可选字段为空不构成阻塞。'
                '输出 {"verdict":"accept 或 revise","summary":"审核意见及可执行的改法"}。',
                **context, proposal=candidates, validation_errors=errors, version=version),
                lambda p: response(("accept", "revise"), "verdict", p))
            publish("reviewer", "review", comments, round_number=number, version=version, artifact=artifact)
            action, rationale = await request(role_prompt(
                "你是模型验证主 Agent",
                '根据本版审核、确定性校验结果和剩余轮次裁决。输出 '
                '{"action":"accept 或 revise 或 stop","summary":"裁决理由"}。'
                "只有 reviewer 通过且 validation_errors 为空才能 accept。",
                **context, proposal=candidates, reviewer=review, review_comments=comments,
                validation_errors=errors, remaining_rounds=total_rounds - number),
                lambda p: response(("accept", "revise", "stop"), "action", p))
            accepted = action == "accept" and review == "accept" and not errors
            feedback = "\n".join([comments, rationale, *errors])
            outcome = "采纳" if accepted else "停止" if action == "stop" or number == total_rounds else "修订"
            decision_text = "\n".join([rationale, *errors])
            publish("main", "decision", f"{outcome} v{version}：{decision_text}",
                    round_number=number, version=version, artifact=artifact)
            if action == "stop":
                break
        else:
            accepted = not errors
            feedback = "\n".join(errors)
            publish("main", "decision", f"采纳 v{version}，计划通过准入。" if accepted else feedback,
                    version=version, artifact=artifact)

        if accepted:
            used_names = {c.name.casefold() for c in job.cases}
            return [Case(case_id=f"{job.job_id}-c{index}", job_id=job.job_id, seq=index,
                         name=manager._unique_name(item["name"], used_names), intent=item["intent"], rebuild_prompt=item["rebuild_prompt"],
                         task=item["task"] or item["name"], contract=item["contract"], scenario=item["scenario"])
                    for index, item in enumerate(candidates)]

    raise PlanRejected("无可执行计划：讨论未通过或额度耗尽。" + (f" {feedback[:400]}" if feedback else ""))
