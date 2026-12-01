"""stage: analyze — LLM 综合归因（失败场景归因是核心用途）。"""

from __future__ import annotations

import json

from ..core.runner import Case, Job, JobManager
from ..llm.jsonl import extract_json
from ..llm.prompts import analyst_prompt

VERDICT_CATEGORIES = {"pass", "accuracy_issue", "tool_suspected_defect", "generator_issue", "mixed"}


def _case_report(case: Case) -> str:
    lines = [f"## {case.name} (status={case.status}, attempt={case.attempt})",
             f"意图: {case.intent}"]
    for s, info in case.stages.items():
        line = f"- {s}: {info.get('status')}"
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


async def run_analyze(mgr: JobManager, job: Job) -> dict:
    reports = "\n\n".join(_case_report(case) for case in job.cases) or "（无用例）"
    messages = analyst_prompt(job.prompt, reports)

    def publish(kind, text):
        mgr.store.emit(job.job_id, "llm.delta", {"kind": kind, "text": text}, stage="analyze")

    for attempt in range(2):
        answer = await mgr.llm.chat(messages, temperature=0.1, structured=True, on_delta=publish)
        try:
            verdict = extract_json(answer)
            if verdict.get("category") not in VERDICT_CATEGORIES:
                raise ValueError("category 必须为规定类型")
            if not isinstance(verdict.get("conclusion"), str) or not verdict["conclusion"].strip():
                raise ValueError("缺少结论")
            if not isinstance(verdict.get("advice"), str):
                raise ValueError("advice 必须为字符串")
        except (TypeError, ValueError) as exc:
            if attempt:
                raise ValueError(f"AI 归因报告格式错误：{exc}") from exc
            messages.append({"role": "user", "content": f"格式校验失败：{exc}。重新输出三个字段的完整 JSON。"})
            continue
        adir = mgr.job_dir(job.job_id) / "analysis"
        adir.mkdir(parents=True, exist_ok=True)
        (adir / "verdict.json").write_text(json.dumps(verdict, ensure_ascii=False, indent=2), "utf-8")
        (adir / "llm_raw.txt").write_text(answer, "utf-8")
        return verdict
