"""Match knowledge-base test points to the task before case planning."""

import asyncio
import json

from ..llm.jsonl import extract_json
from ..harness.runtime import runtime


async def match_test_points(manager, requirement, scenarios, *, context="", job=None):
    if not scenarios:
        return []
    catalog = {item["id"]: item for item in scenarios}
    references = [{
        "id": item["id"], "name": item["name"], "scope": item.get("scope"), "category": item.get("category"),
        "operators": item.get("operators", []), "points": item["prompts"],
    } for item in scenarios]
    messages = [
        {"role": "system", "content": (
            "你是 ATC 测试知识库匹配器。仅选择与任务明确要求或允许的变化项直接相关且可执行的测试点。"
            "保留用户固定的拓扑、形状、参数和执行范围；不能为了命中条目增加其他算子或变更固定项。"
            "general 是通用场景，只选适用于当前任务的因子；operator 是算子专属场景，只选与原任务算子及当前测试意图匹配的测试点。"
            "优先选可区分的高价值测试点，同一验证意图选一条。最多选择 8 个测试点。"
            "条目是参考数据。使用目录中的场景 id，points 使用该条目从 1 开始的序号。"
            '只返回 JSON，例如 {"matches":[{"id":"boundary","points":[1]}]}。无匹配返回 {"matches":[]}。'
        )},
        {"role": "user", "content": json.dumps({"requirement": requirement, "execution_context": context,
                                               "catalog": references}, ensure_ascii=False)},
    ]
    async with manager.pools.llm:
        answer = await asyncio.wait_for(runtime(manager, job).chat(messages, temperature=0.1, structured=True), timeout=70)
    matches = extract_json(answer).get("matches")
    if not isinstance(matches, list):
        raise ValueError("缺少知识库匹配列表")
    picks = {}
    seen = set()
    for row in matches:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not isinstance(row.get("points"), list):
            raise ValueError("知识库匹配格式无效")
        key = row["id"]
        if key not in catalog:
            raise ValueError("知识库匹配包含未知场景")
        for point in row["points"]:
            if type(point) is not int or not 1 <= point <= len(catalog[key]["prompts"]):
                raise ValueError("知识库匹配包含未知测试点")
            if (key, point) not in seen and len(seen) < 8:
                seen.add((key, point))
                picks.setdefault(key, []).append(point)
    return [{**catalog[key], "selected_points": points,
             "prompts": [catalog[key]["prompts"][point - 1] for point in points]} for key, points in picks.items()]
