"""LLM 输出后处理：剥围栏、抽取 JSON、宽松修复。"""

from __future__ import annotations

import json
import re


def strip_fences(text: str) -> str:
    m = re.search(r"```(?:json|JSON)?\s*\n(.*?)```", text, re.S)
    if m:
        return m.group(1).strip()
    return text.strip()


def extract_json(text: str) -> dict:
    """从 LLM 回答中提取首个 JSON 对象；容忍围栏/前后缀/尾逗号。"""
    s = strip_fences(text)
    start = s.find("{")
    if start < 0:
        raise ValueError("回答中未找到 JSON 对象")
    depth = 0
    in_str = False
    esc = False
    for i, ch in enumerate(s[start:], start):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                cand = s[start:i + 1]
                try:
                    return json.loads(cand)
                except json.JSONDecodeError:
                    fixed = re.sub(r",\s*([}\]])", r"\1", cand)  # 尾逗号
                    return json.loads(fixed)
    raise ValueError("JSON 对象不完整（括号不闭合）")
