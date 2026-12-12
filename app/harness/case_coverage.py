"""Coverage from produced models, with candidate gaps for the next round."""

from collections import defaultdict
from itertools import combinations
import json


def _factor_values(factors):
    values = {}
    for index, value in enumerate(factors["inputs"]):
        values[f"输入 {index + 1} 形状"] = value["shape"]
        values[f"输入 {index + 1} 类型"] = value["dtype"]
    for index, operator in enumerate(factors["operators"]):
        for key, value in operator["attrs"].items():
            if isinstance(value, (str, int, float, list)):
                values[f"{operator['op']}[{index + 1}].{key}"] = value
    return {key: json.dumps(value, ensure_ascii=False, sort_keys=True) for key, value in values.items()}


def case_coverage(cases):
    admitted = {}
    stage_signatures = defaultdict(set)
    failures = []
    duplicate_count = 0
    for case in cases:
        built = case.stages.get("onnx_build", {})
        coverage = (built.get("summary") or {}).get("coverage")
        if built.get("status") == "passed" and coverage:
            sig = coverage["signature"]
            duplicate_count += sig in admitted
            admitted[sig] = coverage["factors"]
            for stage, info in case.stages.items():
                if info.get("status") == "passed":
                    stage_signatures[stage].add(sig)
        if case.status == "failed":
            failed = next(((stage, info) for stage, info in case.stages.items() if info.get("status") == "failed"), None)
            if failed:
                stage, info = failed
                failures.append({"case_id": case.case_id, "name": case.name, "stage": stage,
                                 "triage": info.get("triage"), "error": (info.get("error") or "")[:240]})

    families = defaultdict(list)
    for factors in admitted.values():
        family = tuple(operator["op"] for operator in factors["operators"])
        families[family].append(_factor_values(factors))

    candidates = []
    for family, samples in families.items():
        domains = defaultdict(set)
        for sample in samples:
            for factor, value in sample.items():
                domains[factor].add(value)
        varying = [key for key, values in domains.items() if len(values) > 1][:16]
        for left, right in combinations(varying, 2):
            observed = {(row[left], row[right]) for row in samples if left in row and right in row}
            found = False
            for a in sorted(domains[left])[:16]:
                for b in sorted(domains[right])[:16]:
                    if (a, b) not in observed:
                        candidates.append({"operators": list(family), "values": {left: json.loads(a), right: json.loads(b)}})
                        found = True
                        break
                if found:
                    break
            if len(candidates) >= 8:
                break
        if len(candidates) >= 8:
            break
    return {"unique_models": len(admitted), "duplicates": duplicate_count,
            "passed_by_stage": {stage: len(signatures) for stage, signatures in stage_signatures.items()},
            "potential_gaps": candidates, "recent_failures": failures[-8:]}
