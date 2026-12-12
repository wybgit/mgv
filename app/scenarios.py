"""Reusable prompts applied to the requirements of each new job."""

from uuid import uuid4

from .config import load_settings, save_settings
from .test_knowledge import BASELINE, CUSTOM, SCENARIOS

BUILTINS = [
    {"id": "boundary", "category": BASELINE, "name": "边界值", "prompts": [
        "覆盖需求允许的最小输入尺寸、通道数或其他离散参数端点；优先选择有效边界。",
        "覆盖需求允许的最大有效参数或临界形状，保持模型规模可执行；无法确定上界时使用明确的相邻临界值。",
    ]},
    {"id": "common", "category": BASELINE, "name": "常用参数", "prompts": [
        "为需求中的算子选择实际最常用的合法输入形状和参数组合，覆盖典型使用路径。",
        "补测另一组常用参数组合，优先改变一个可独立验证的参数；避免重复原需求中的具体组合。",
    ]},
] + SCENARIOS


def _saved():
    return load_settings().get("scenarios", [])


def list_scenarios():
    # Older settings may contain an edited copy of the retired built-in.
    saved = {entry["id"]: entry for entry in _saved() if entry["id"] != "dual-soc-conv-endpoints"}
    catalog = {entry["id"]: {"version": 1, "source": "mgv 内置场景", **entry} for entry in BUILTINS}
    for key, entry in saved.items():
        catalog[key] = {**catalog.get(key, {}), **entry}
    return [{"version": 1, "category": CUSTOM, "scope": _default_scope(entry),
             **{k: v for k, v in entry.items() if k != "revisions"}}
            for entry in catalog.values()]


def _default_scope(entry: dict) -> str:
    return "operator" if entry.get("operators") else "general"


def scenario_history(scenario_id: str) -> list:
    current = next((entry for entry in list_scenarios() if entry["id"] == scenario_id), None)
    if current is None:
        raise KeyError(scenario_id)
    saved = next((entry for entry in _saved() if entry["id"] == scenario_id), {})
    return [current, *saved.get("revisions", [])]


def save_scenario(name: str, prompts: list[str], metadata: dict | None = None,
                  scenario_id: str | None = None, version: int | None = None) -> dict:
    entries = list_scenarios()
    if any(item["name"].casefold() == name.casefold() and item["id"] != scenario_id for item in entries):
        raise ValueError("场景名称已存在")
    saved = _saved()
    entry = {"id": scenario_id or uuid4().hex, "name": name, "prompts": list(dict.fromkeys(prompts)),
             "version": 1, **(metadata or {})}
    if scenario_id:
        revisions = scenario_history(scenario_id)
        if version != revisions[0]["version"]:
            raise ValueError("该场景已有新版本，请刷新后编辑")
        for key in ("scope", "category", "conv_harness", "planning_enabled"):
            if key in revisions[0]:
                entry.setdefault(key, revisions[0][key])
        entry["version"] = version + 1
        entry["revisions"] = revisions
    entry.setdefault("category", CUSTOM)
    entry.setdefault("scope", _default_scope(entry))
    save_settings({"scenarios": [item for item in saved if item["id"] != entry["id"]] + [entry]})
    return {k: v for k, v in entry.items() if k != "revisions"}


def add_scenario(name: str, prompts: list[str]) -> dict:
    return save_scenario(name, prompts)


def select_scenarios(ids: list[str]) -> list[dict]:
    by_id = {entry["id"]: entry for entry in list_scenarios()}
    if not all(key in by_id for key in ids):
        raise ValueError("所选测试场景已不可用，请刷新场景列表")
    return [by_id[key] for key in dict.fromkeys(ids)]


def scenario_matches(entry: dict, *, target: str | None = None, operators=(), toolkits=(), conv_harness=False) -> bool:
    platforms = entry.get("targets") or []
    ops = entry.get("operators") or []
    versions = entry.get("toolkits") or []
    return (entry.get("planning_enabled", True)
            and (not conv_harness or entry.get("conv_harness", True))
            and (not platforms or target in platforms)
            and (not ops or bool(set(ops) & set(operators)))
            and (not versions or bool(set(versions) & set(toolkits))))
