from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.harness.prompt import parse_intent
from app.llm.jsonl import extract_json
from app.stages.analyze import _validate_findings


def grade(passed: bool, reason: str) -> dict:
    return {"pass": passed, "score": int(passed), "reason": reason}


def check_analysis(output, context):
    variables = context["vars"]
    audit = variables["audit"]
    cases = [SimpleNamespace(case_id=case_id, status="failed") for case_id in audit["case_ids"]]
    try:
        verdict = extract_json(output)
        raw_stages = [item["stage"] for item in verdict["findings"]]
        findings = _validate_findings(verdict, cases, audit["evidence"])
    except (ValueError, KeyError, TypeError):
        return grade(False, "归因结构、用例覆盖或证据引用不符合规范。")
    expected = variables["expected"]
    if len(findings) != 1 or raw_stages != [expected["stage"]] or findings[0]["confidence"] != expected["confidence"]:
        return grade(False, "未正确按共同原因分组，或原始回答的阶段、确认程度不符合预期。")
    if expected.get("category") and expected["category"] != verdict.get("category"):
        return grade(False, "归因类别不符合判定。")
    if findings[0]["confidence"] == "confirmed":
        cited = set(findings[0]["evidence_ids"])
        if {item["case_id"] for item in audit["evidence"] if item["id"] in cited} != set(audit["case_ids"]):
            return grade(False, "已确认的分组缺少部分用例的证据。")
    return grade(True, "分组、原因阶段、确认程度和证据引用符合预期。")


def check_intent(output, context):
    expected = context["vars"]["expected"]
    try:
        plan = parse_intent(output)
    except (TypeError, ValueError):
        return grade(False, "Response does not satisfy the shared mgv intent schema or Conv constraints.")

    if "clarification_contains_any" in expected:
        if plan.sweep is not None:
            return grade(False, "The request needs clarification; the plan invented a runnable sweep.")
        text = " ".join(plan.clarifications).casefold()
        if not any(term.casefold() in text for term in expected["clarification_contains_any"]):
            return grade(False, "The clarification did not identify the ambiguity or unsupported requirement.")
        return grade(True, "Unclear or unsupported intent produced an actionable clarification.")

    if plan.sweep is None or plan.clarifications:
        return grade(False, "The explicit supported request should produce a runnable sweep.")
    actual = plan.sweep.model_dump()
    for name, values in expected["axes"].items():
        if set(actual[name]) != set(values):
            return grade(False, f"{name}: expected {values}, got {actual[name]}.")

    points = {tuple(size) for size in actual["resolutions"]}
    if "exact_resolutions" in expected and points != {tuple(size) for size in expected["exact_resolutions"]}:
        return grade(False, f"Resolution pairs must exactly match {expected['exact_resolutions']}; got {sorted(points)}.")
    missing = {tuple(point) for point in expected.get("required_resolutions", [])} - points
    if missing:
        return grade(False, f"Missing required resolution endpoints: {sorted(missing)}.")
    if "resolution_bounds" in expected:
        (min_h, min_w), (max_h, max_w) = expected["resolution_bounds"]
        out_of_bounds = sorted((h, w) for h, w in points if not (min_h <= h <= max_h and min_w <= w <= max_w))
        if out_of_bounds:
            return grade(False, f"Resolution points outside the approved range: {out_of_bounds}.")
    return grade(True, "Resolution pairs, test boundaries, and all specified Conv axes are preserved.")
