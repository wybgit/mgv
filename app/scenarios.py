"""Reusable prompts applied to the requirements of each new job."""

from uuid import uuid4

from .config import load_settings, save_settings

BUILTINS = [
    {"id": "boundary", "name": "边界值", "prompts": [
        "覆盖需求允许的最小输入尺寸、通道数或其他离散参数端点；优先选择有效边界。",
        "覆盖需求允许的最大有效参数或临界形状，保持模型规模可执行；无法确定上界时使用明确的相邻临界值。",
    ]},
    {"id": "common", "name": "常用参数", "prompts": [
        "为需求中的算子选择实际最常用的合法输入形状和参数组合，覆盖典型使用路径。",
        "补测另一组常用参数组合，优先改变一个可独立验证的参数；避免重复原需求中的具体组合。",
    ]},
]


def list_scenarios():
    return [*BUILTINS, *load_settings().get("scenarios", [])]


def add_scenario(name: str, prompts: list[str]) -> dict:
    scenarios = list_scenarios()
    if any(item["name"].casefold() == name.casefold() for item in scenarios):
        raise ValueError("场景名称已存在")
    entry = {"id": uuid4().hex, "name": name, "prompts": list(dict.fromkeys(prompts))}
    save_settings({"scenarios": [*scenarios[len(BUILTINS):], entry]})
    return entry


def select_scenarios(ids: list[str]) -> list[dict]:
    by_id = {entry["id"]: entry for entry in list_scenarios()}
    if not all(key in by_id for key in ids):
        raise ValueError("所选测试场景已不可用，请刷新场景列表")
    return [by_id[key] for key in dict.fromkeys(ids)]
