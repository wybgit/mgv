"""stage: analyze — LLM 综合归因（失败场景归因是核心用途）。"""

from __future__ import annotations

import json

from ..core.runner import Case, Job, JobManager
from ..llm.jsonl import extract_json
from ..llm.prompts import analyst_prompt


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
        lines.append(f"- 比对明细: cosine={cmp_r['cosine']} max_abs={cmp_r['max_abs']:.4g}"
                     f" p95={cmp_r['p95_abs']:.4g}")
    return "\n".join(lines)


async def run_analyze(mgr: JobManager, job: Job) -> dict:
    fallback = {
        "category": "pass" if job.cases and all(c.status == "passed" for c in job.cases) else "mixed",
        "conclusion": f"{sum(1 for c in job.cases if c.status == 'passed')}/{len(job.cases)} 用例通过",
        "advice": "",
    }
    try:
        reports = "\n\n".join(_case_report(c) for c in job.cases) or "（无用例）"
        answer = await mgr.llm.chat(
            analyst_prompt(job.prompt, reports),
            on_delta=lambda kind, text: mgr.store.emit(
                job.job_id, "llm.delta", {"kind": kind, "text": text}, stage="analyze"))
        verdict = extract_json(answer)
        adir = mgr.job_dir(job.job_id) / "analysis"
        adir.mkdir(parents=True, exist_ok=True)
        (adir / "verdict.json").write_text(json.dumps(verdict, ensure_ascii=False, indent=2),
                                           "utf-8")
        (adir / "llm_raw.txt").write_text(answer, "utf-8")
        return verdict
    except Exception as e:  # noqa: BLE001 — 分析失败降级不阻塞任务收尾
        mgr.store.emit(job.job_id, "stage.log",
                       {"line": f"analyze 降级: {e}", "level": "warn"}, stage="analyze")
        return fallback
