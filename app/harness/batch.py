"""Hard limits for explicitly numbered Chinese campaign instructions."""
from __future__ import annotations

import re


def batch_policy(requirement: str, batch: int):
    amount = re.search(r"每\s*(?:一)?(?:批|轮)\s*(?:只|仅|恰好|固定|生成|设计|测试|执行|安排|包含|规划|有|\s)*([一二两三四五六七八]|[1-8])\s*(?:个|条)\s*(?:测试)?用例", requirement)
    count = None
    if amount:
        value = amount[1].replace("两", "二")
        count = int(value) if value.isdigit() else "一二三四五六七八".index(value) + 1
    parts = re.split(r"第\s*([0-9]+|[一二三四五六七八九十])\s*(?:批|轮)", requirement)
    current = []
    for num, clause in zip(parts[1::2], parts[2::2]):
        n = int(num) if num.isdigit() else "一二三四五六七八九十".index(num) + 1
        if n == batch:
            current.append(re.split("[。；;\n]", clause, maxsplit=1)[0].strip(" ，,"))
    return count, " ".join(current)


def check_batch(items, count, instruction):
    if count and len(items) != count:
        raise ValueError(f"本批要求 {count} 个用例，实际给出 {len(items)} 个")
    groups = set(re.findall(r"\bgroup\s*(?:=|为|取)\s*(\d+)(?![\d、,，/])", instruction, re.I))
    if len(groups) != 1 or not re.search("只测|仅测|只验证|仅验证", instruction):
        return
    required = int(next(iter(groups)))
    for item in items:
        conv = [node for node in item["contract"]["nodes"] if node["op"] == "Conv"]
        if len(conv) != 1:
            continue
        if conv[0]["attrs"].get("group", 1) != required:
            raise ValueError(f"当前批仅测试 group={required}，请保留其他批次待后续规划")
