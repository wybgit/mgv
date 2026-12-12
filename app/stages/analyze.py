"""stage: analyze — LLM 综合归因（失败场景归因是核心用途）。"""

from __future__ import annotations

import asyncio
from collections import Counter
import json

from ..core.runner import Case, Job, JobManager, STAGE_ORDER
from ..llm.jsonl import extract_json
from ..harness.runtime import runtime
from ..llm.prompts import FAILURE_ANALYSIS_VERSION, analyst_prompt
from .analysis_evidence import ARTIFACT_CASE_LIMIT, CASE_LIMIT, collect_case_artifacts

VERDICT_CATEGORIES = {"pass", "accuracy_issue", "tool_suspected_defect", "generator_issue", "mixed"}


def _case_report(case: Case) -> str:
    lines = [f"## {case.case_id} · {case.name[:200]} (status={case.status}, attempt={case.attempt})",
             f"意图: {case.intent[:400]}"]
    for s, info in case.stages.items():
        line = f"- {s}: {info.get('status')}"
        if info.get("triage"):
            line += f" ({info['triage']})"
        if info.get("summary"):
            line += f" {json.dumps(info['summary'], ensure_ascii=False)[:200]}"
        if info.get("error"):
            line += f" ERROR: {str(info['error'])[:300]}"
        lines.append(line)
    cmp_r = getattr(case, "compare_result", None)
    if cmp_r:
        metrics = {k: cmp_r.get(k) for k in ("cosine", "max_abs", "p95_abs", "outputs", "pass")}
        lines.append("- 比对明细: " + json.dumps(metrics, ensure_ascii=False))
    return "\n".join(lines)


def _collect(mgr, job, cases):
    groups = {}
    for case in cases:
        if case.status != "failed":
            continue
        signature = tuple((stage, info.get("triage")) for stage, info in case.stages.items() if info.get("status") == "failed")
        groups.setdefault(signature, []).append(case)
    representatives = [members[0] for members in groups.values()]
    remaining = [case for members in groups.values() for case in members[1:]]
    ordered = (representatives + remaining + [case for case in cases if case.status != "failed"])[:CASE_LIMIT]
    evidence = []
    reports = []
    budget = 24500
    for index, case in enumerate(ordered):
        body = [_case_report(case)]
        if index < ARTIFACT_CASE_LIMIT and budget:
            for entry in collect_case_artifacts(mgr, job, case):
                if budget < 500:
                    break
                excerpt = entry["excerpt"]
                if len(excerpt) > budget:
                    excerpt = excerpt[:budget - 15] + " …（节选）"
                budget -= len(excerpt)
                evidence_id = f"E{len(evidence) + 1}"
                evidence.append({**entry, "id": evidence_id, "excerpt": excerpt,
                                 "case_id": case.case_id, "attempt": case.attempt})
                label = "本地核验" if entry.get("diagnostic") else "产物"
                body.append(f"[{evidence_id} / {label} / {entry['job_id']} / {entry['path']}]\n{excerpt}")
        reports.append("\n".join(body))
    counts = dict(Counter(case.status for case in cases))
    scope = {"total": len(cases), "statuses": counts, "reviewed": len(ordered),
             "reviewed_failed": sum(case.status == "failed" for case in ordered)}
    header = "用例状态统计：" + json.dumps(scope, ensure_ascii=False) + "。先抽样不同失败阶段与类型。产物属限量节选。"
    return "\n\n".join([header, *reports]), evidence, ordered, scope


def _validate_findings(verdict, ordered, evidence):
    failed = {case.case_id for case in ordered if case.status == "failed"}
    findings = verdict.get("findings", [] if not failed else None)
    sources = {entry["id"]: entry["case_id"] for entry in evidence}
    verified_stages = {"initializer_override_confirmed": "golden", "exact_tolerance": "compare"}
    known = {}
    for entry in evidence:
        if stage := verified_stages.get(entry.get("diagnostic")):
            known.setdefault(entry["case_id"], set()).add(stage)
    if not isinstance(findings, list) or len(findings) > CASE_LIMIT or bool(findings) != bool(failed):
        raise ValueError("findings 必须按失败用例填写，且无失败时为空")
    for item in findings:
        if not isinstance(item, dict):
            raise ValueError("findings 元素必须为对象")
        case_ids, references = item.get("case_ids"), item.get("evidence_ids")
        if not isinstance(case_ids, list) or not case_ids or any(not isinstance(key, str) or key not in failed for key in case_ids):
            raise ValueError("findings 必须引用输入中的失败用例 ID")
        if not isinstance(references, list) or any(not isinstance(key, str) or sources.get(key) not in case_ids for key in references):
            raise ValueError("证据编号必须对应到本组失败用例")
        if item.get("stage") not in (*STAGE_ORDER, "unknown") or item.get("confidence") not in ("confirmed", "suspected", "insufficient"):
            raise ValueError("stage 或 confidence 不符合枚举")
        if item["confidence"] == "confirmed" and not references:
            raise ValueError("已确认的原因需要引用证据编号")
        if any(not isinstance(item.get(key), str) or not item[key].strip() or len(item[key]) > 1200
               for key in ("cause", "next_check")):
            raise ValueError("cause 与 next_check 必须为简短非空文本")
        for stage in STAGE_ORDER:
            if all(stage in known.get(key, ()) for key in case_ids):
                item["stage"] = stage
                break
    if failed != {case_id for item in findings for case_id in item["case_ids"]}:
        raise ValueError("每个提供的失败用例都应归入一组")
    return findings


async def run_analyze(mgr: JobManager, job: Job, *, cases: list[Case] | None = None,
                      round_number: int | None = None) -> dict:
    reports, evidence, ordered, scope = await asyncio.to_thread(_collect, mgr, job, job.cases if cases is None else cases)
    messages = analyst_prompt(job.prompt[:8000], reports)

    def publish(kind, text):
        mgr.store.emit(job.job_id, "llm.delta", {"kind": kind, "text": text}, stage="analyze")

    for attempt in range(2):
        answer = await runtime(mgr, job).chat(messages, temperature=0.1, structured=True, on_delta=publish)
        try:
            verdict = extract_json(answer)
            if verdict.get("category") not in VERDICT_CATEGORIES:
                raise ValueError("category 必须为规定类型")
            if not isinstance(verdict.get("conclusion"), str) or not verdict["conclusion"].strip():
                raise ValueError("缺少结论")
            if not isinstance(verdict.get("advice"), str):
                raise ValueError("advice 必须为字符串")
            if verdict["category"] == "pass" and any(case.status != "passed" for case in ordered):
                raise ValueError("存在失败或未完成用例，禁止将整项验证判定为 pass")
            verdict["findings"] = _validate_findings(verdict, ordered, evidence)
        except (TypeError, ValueError) as exc:
            if attempt:
                raise ValueError(f"AI 归因报告格式错误：{exc}") from exc
            messages.append({"role": "user", "content": f"格式校验失败：{exc}。按模板重新输出含 findings 的完整 JSON。"})
            continue
        adir = mgr.job_dir(job.job_id) / "analysis"
        if round_number is not None:
            adir /= f"round_{round_number}"
        adir.mkdir(parents=True, exist_ok=True)
        (adir / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2), "utf-8")
        verdict["evidence_count"] = len(evidence)
        verdict["analysis_version"] = FAILURE_ANALYSIS_VERSION
        verdict["scope"] = scope
        verdict["diagnostics"] = [{"case_id": entry["case_id"], "code": entry["diagnostic"],
                                   "message": entry["excerpt"]}
                                  for entry in evidence if "diagnostic" in entry]
        verdict["evidence_path"] = (adir / "evidence.json").relative_to(mgr.job_dir(job.job_id)).as_posix()
        (adir / "verdict.json").write_text(json.dumps(verdict, ensure_ascii=False, indent=2), "utf-8")
        (adir / "llm_raw.txt").write_text(answer, "utf-8")
        return verdict
