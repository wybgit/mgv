"""Run an autonomous ATC job directly, without a web server, or via a running MGV."""
import argparse
import asyncio
import json
import sys

from pydantic import TypeAdapter

from .api.jobs import JobOptions, PromptText
from .config import DB_FILE
from .core.events import EventStore
from .core.runner import JobManager
from .harness.__main__ import request
from .llm.client import LLMClient
from .tools.mindcmd_adapter import MindcmdTool


def report(job):
    cases = job["cases"]
    stages = ("onnx_build", "golden", "atc_compile", "funcsim", "compare")
    passed = {stage: sum(c["stages"].get(stage, {}).get("status") == "passed" for c in cases)
              for stage in stages}
    verified = bool(cases) and job["status"] == "completed" and all(
        c["status"] == "passed" and all(c["stages"].get(s, {}).get("status") == "passed" for s in stages)
        for c in cases)
    progress = job.get("harness_progress", {})
    target = job.get("options", {}).get("batch_limit")
    if target and progress.get("rounds_completed", 0) < target:
        verified = False
    options = job.get("options", {})
    results = []
    for case in cases:
        timeline = case["stages"]
        failure = next((name for name, info in timeline.items() if info.get("status") == "failed"), None)
        precision = timeline.get("compare", {}).get("summary") or {}
        platform = timeline.get("atc_compile", {}).get("summary") or {}
        results.append({
            "case_id": case.get("case_id"), "name": case.get("name"), "batch": case.get("harness_round"),
            "attempt": case.get("attempt"), "status": case["status"], "failed_stage": failure,
            "error": timeline.get(failure, {}).get("error"), "observed_soc": platform.get("observed_soc"),
            "precision": {k: precision[k] for k in ("cosine", "threshold", "max_abs", "p95_abs") if k in precision},
        })
    return dict(job_id=job["job_id"], backend=options.get("agent_backend"), soc=options.get("soc"),
                results=results, batches=progress.get("rounds_completed"),
                stop_reason=progress.get("stop_reason"), status=job["status"], verified=verified,
                cases=len(cases), passed=passed, analysis=job.get("analysis_status"),
                error=job.get("execution_error") or job.get("analysis_error"), verdict=job.get("verdict"))


async def run(args):
    prompt = TypeAdapter(PromptText).validate_python(args.prompt or sys.stdin.read())
    options = JobOptions(mode="full_auto", use_platform_profile=True, soc=args.soc,
                         agent_backend=args.backend, max_discussion_rounds=args.rounds,
                         force_discussion=args.discuss, use_knowledge_base=args.knowledge,
                         continuous=args.continuous or bool(args.batches), batch_limit=args.batches).model_dump(exclude_none=True)
    if args.server:
        response = await asyncio.to_thread(request, args.server, "/api/jobs", dict(prompt=prompt, options=options))
        job_id = response["job_id"]
        print(job_id, file=sys.stderr, flush=True)
        while True:
            job = await asyncio.to_thread(request, args.server, "/api/jobs/" + job_id)
            if job["status"] not in ("running", "pending", "paused"):
                return report(job)
            await asyncio.sleep(2)
    store = EventStore(DB_FILE)
    await store.open()
    manager = JobManager(store=store, llm=LLMClient(), tool=MindcmdTool())
    try:
        job_id = await manager.submit(prompt, options)
        print(job_id, file=sys.stderr, flush=True)
        task = manager._tasks[job_id]
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            await manager.cancel(job_id)
            await task
            raise
        return report(await manager.job_snapshot(job_id))
    finally:
        await manager.shutdown()
        await store.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt", nargs="?", help="验证需求，省略时从 stdin 读取")
    parser.add_argument("--server", help="使用运行中的 MGV，例如 http://127.0.0.1:8600")
    parser.add_argument("--backend", choices=["configured", "opencode", "claude"], default="configured")
    parser.add_argument("--soc", default="Hi3519DV500")
    parser.add_argument("--rounds", type=int, choices=[1, 2, 3], default=3)
    parser.add_argument("--discuss", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--knowledge", action="store_true")
    strategy = parser.add_mutually_exclusive_group()
    strategy.add_argument("--continuous", action="store_true")
    strategy.add_argument("--batches", type=int, help="指定泛化批次数，独立于每批的审核轮数")
    try:
        result = asyncio.run(run(parser.parse_args()))
    except (ValueError, OSError) as exc:
        print(json.dumps({"verified": False, "error": str(exc)[:500]}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["verified"] and result["analysis"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
