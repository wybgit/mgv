"""stage: generate — LLM 生成 IR JSON（thought/answer 双流实时推送）。"""

from __future__ import annotations

import json
from pathlib import Path

from ..core.runner import Case, Job, JobManager
from ..llm.client import LLMError
from ..llm.jsonl import extract_json
from ..harness.runtime import runtime
from ..llm.prompts import generator_prompt


async def run_generate(mgr: JobManager, job: Job, case: Case) -> dict:
    store = mgr.store
    gdir = mgr.case_dir(job, case) / "generate"
    gdir.mkdir(parents=True, exist_ok=True)
    case.llm_dir = gdir  # 回炉时取上一版错误用

    if case.archive_seed is not None:
        source = mgr.job_dir(job.job_id) / "archive" / case.case_id / "ir.json"
        return _save_ir(case, gdir, json.loads(source.read_text("utf-8")))

    if case.harness_spec is not None:
        from ..harness.spec import ConvCase, build_ir

        ir = build_ir(ConvCase(**case.harness_spec))
        return _save_ir(case, gdir, ir)

    # 回炉场景：注入上一次错误（runner 在 case.last_error 记录）
    repair_hint = None
    if getattr(case, "last_error", None):
        repair_hint = case.last_error
    # rebuild_prompt 兜底：旧任务恢复缺该字段时退回 intent，绝不让 LLM 收到空描述自由发挥
    prompt_text = case.rebuild_prompt or case.intent
    context = job.options.get("seed_reference", {}).get("prompt_context")
    if context and context not in prompt_text:
        prompt_text += "\n\n" + context
    if case.contract:
        prompt_text += "\n\n必须保持以下结构化规格中的拓扑、张量名称与顺序、数据和属性：\n"
        prompt_text += json.dumps(case.contract, ensure_ascii=False)
    messages = generator_prompt(prompt_text, repair_hint)
    (gdir / "prompt.json").write_text(json.dumps(
        {"messages": messages},
        ensure_ascii=False, indent=2), "utf-8")

    def on_delta(kind: str, text: str):
        store.emit(job.job_id, "llm.delta", {"kind": kind, "text": text},
                   case_id=case.case_id, stage="generate")

    try:
        answer = await runtime(mgr, job).chat(messages, on_delta=on_delta, temperature=0.1, structured=True)
    except LLMError as exc:
        (gdir / "llm_raw.txt").write_text(exc.partial, "utf-8")
        (gdir / "llm_error.txt").write_text(str(exc), "utf-8")
        raise
    (gdir / "llm_raw.txt").write_text(answer, "utf-8")

    ir = extract_json(answer)  # 解析失败抛错 → generator_fault 回炉
    return _save_ir(case, gdir, ir)


def _save_ir(case: Case, directory: Path, ir: dict) -> dict:
    ir["Case_Name"] = case.name
    ir.setdefault("Case_Purpose", case.intent)
    ir.setdefault("Framework", "onnx")
    ir.setdefault("Opset", 13)
    (directory / "ir.json").write_text(json.dumps(ir, ensure_ascii=False, indent=2), "utf-8")
    case.ir = ir
    return {"nodes": len(ir.get("Nodes", [])), "opset": ir.get("Opset")}
