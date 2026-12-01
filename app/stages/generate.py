"""stage: generate — LLM 生成 IR JSON（thought/answer 双流实时推送）。"""

from __future__ import annotations

import json

from ..core.runner import Case, Job, JobManager
from ..llm.client import LLMError
from ..llm.jsonl import extract_json
from ..llm.prompts import generator_prompt


async def run_generate(mgr: JobManager, job: Job, case: Case) -> dict:
    store = mgr.store
    gdir = mgr.case_dir(job, case) / "generate"
    gdir.mkdir(parents=True, exist_ok=True)
    case.llm_dir = gdir  # 回炉时取上一版错误用

    # 回炉场景：注入上一次错误（runner 在 case.last_error 记录）
    repair_hint = None
    if getattr(case, "last_error", None):
        repair_hint = case.last_error
    # rebuild_prompt 兜底：旧任务恢复缺该字段时退回 intent，绝不让 LLM 收到空描述自由发挥
    prompt_text = case.rebuild_prompt or case.intent
    messages = generator_prompt(prompt_text, repair_hint)
    (gdir / "prompt.json").write_text(json.dumps(
        {"messages": messages},
        ensure_ascii=False, indent=2), "utf-8")

    def on_delta(kind: str, text: str):
        store.emit(job.job_id, "llm.delta", {"kind": kind, "text": text},
                   case_id=case.case_id, stage="generate")

    try:
        answer = await mgr.llm.chat(messages, on_delta=on_delta, temperature=0.1, structured=True)
    except LLMError as exc:
        (gdir / "llm_raw.txt").write_text(exc.partial, "utf-8")
        (gdir / "llm_error.txt").write_text(str(exc), "utf-8")
        raise
    (gdir / "llm_raw.txt").write_text(answer, "utf-8")

    ir = extract_json(answer)  # 解析失败抛错 → generator_fault 回炉
    ir["Case_Name"] = case.name
    ir.setdefault("Case_Purpose", case.intent)
    ir.setdefault("Framework", "onnx")
    ir.setdefault("Opset", 13)
    (gdir / "ir.json").write_text(json.dumps(ir, ensure_ascii=False, indent=2), "utf-8")
    case.ir = ir
    return {"nodes": len(ir.get("Nodes", [])), "opset": ir.get("Opset")}
