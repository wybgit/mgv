"""JobManager + CaseRunner：执行模型核心。

stage 链（case 级 7 节点）+ job 级 plan/analyze。
失败分诊：generator_fault → 回炉（预算内）；tool_fault/suspected_defect → 保留现场。
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from .events import EventStore
from ..config import JOBS_DIR, load_settings, load_api_key
from .pools import ResourcePools

# stage 定义：(名称, 资源池, 超时秒, 分诊)
CASE_STAGES: list[dict[str, Any]] = [
    {"name": "generate",   "pool": "llm",    "timeout_s": 600,  "triage": "generator_fault"},
    {"name": "ir_check",   "pool": None,     "timeout_s": 60,   "triage": "generator_fault"},
    {"name": "onnx_build", "pool": None,     "timeout_s": 120,  "triage": "generator_fault"},
    {"name": "golden",     "pool": None,     "timeout_s": 300,  "triage": "generator_fault"},
    {"name": "atc_compile", "pool": "docker", "timeout_s": 1800, "triage": "suspected_defect"},
    {"name": "funcsim",   "pool": "docker", "timeout_s": 900,  "triage": "suspected_defect"},
    {"name": "compare",   "pool": None,     "timeout_s": 120,  "triage": "suspected_defect"},
]
JOB_STAGES = ["plan", "analyze"]
STAGE_ORDER = [s["name"] for s in CASE_STAGES]


_ARTIFACT_KINDS = [
    ("model_release.om", "release_om"), ("inst.om", "inst_om"),
    ("model_original.om", "orig_om"), ("om.json", "om_json"),
    ("cnn_net_tree", "atc_dot"), ("result", "cmp_csv"),
    ("funcsim_debug.log", "sim_log"), ("mapper_debug.log", "mapper_log"),
    ("atc_perf.csv", "perf_csv"), ("calibration_param.txt", "calib"),
]


def _artifact_kind(name: str, rel: str) -> str | None:
    for pat, kind in _ARTIFACT_KINDS:
        if pat in name:
            return kind
    if "/dump/" in rel or "/bin/" in rel:
        return "sim_dump"
    return None


class CancelToken:
    def __init__(self):
        self.event = asyncio.Event()
        self.containers: set[str] = set()

    def cancel(self):
        self.event.set()

    @property
    def cancelled(self) -> bool:
        return self.event.is_set()


@dataclass
class Case:
    case_id: str
    job_id: str
    name: str
    intent: str
    seq: int = 0
    attempt: int = 0
    status: str = "pending"  # pending/running/passed/failed/cancelled
    stages: dict[str, dict] = field(default_factory=dict)  # name -> {status,summary,error,ts,attempt}
    rebuild_prompt: str = ""
    retry_used: int = 0
    task: str = ""
    scenario: str = ""
    history: dict[int, dict] = field(default_factory=dict)
    last_error: str = ""  # 回炉注入的上一轮错误
    ir: dict | None = None  # 生成后缓存（进程内）
    npu_report: dict | None = None
    compare_result: dict | None = None


@dataclass
class Job:
    job_id: str
    prompt: str
    status: str = "running"  # running/paused/completed/failed/cancelled/interrupted
    options: dict = field(default_factory=dict)
    created_ts: float = field(default_factory=time.time)
    stats: dict = field(default_factory=dict)
    cases: list[Case] = field(default_factory=list)
    verdict: dict = field(default_factory=dict)
    coverage: dict = field(default_factory=dict)
    supplement: dict = field(default_factory=dict)
    token: CancelToken = field(default_factory=CancelToken)


class JobManager:
    def __init__(self, store: EventStore, llm, tool):
        self.store = store
        self.llm = llm
        self.tool = tool
        self.pools = ResourcePools()
        self.jobs: dict[str, Job] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._stage_impls: dict[str, Callable] = {}  # 由 stages/ 注册
        self._artifact_handlers: dict[str, Callable] = {}
        self._register_default_stages()

    # ---------- 注册 ----------
    def register_stage(self, name: str, impl: Callable):
        self._stage_impls[name] = impl

    def _register_default_stages(self):
        from ..stages.generate import run_generate
        from ..stages.ir_check import run_ir_check
        from ..stages.onnx_build import run_onnx_build
        from ..stages.golden import run_golden_stage
        from ..stages.npu import run_atc_compile, run_funcsim
        from ..stages.compare import run_compare
        self.register_stage("generate", run_generate)
        self.register_stage("ir_check", run_ir_check)
        self.register_stage("onnx_build", run_onnx_build)
        self.register_stage("golden", run_golden_stage)
        self.register_stage("atc_compile", run_atc_compile)
        self.register_stage("funcsim", run_funcsim)
        self.register_stage("compare", run_compare)

    # ---------- 生命周期 ----------
    async def submit(self, prompt: str, options: dict | None = None,
                     scenario_ids: list[str] | None = None) -> str:
        cfg = load_settings()
        opts = {**{k: v for k, v in {
            "do_convert": cfg["verify"]["do_convert"],
            "do_golden": cfg["verify"]["do_golden"],
            "do_atc": cfg["verify"]["do_atc"],
            "do_funcsim": cfg["verify"]["do_funcsim"],
            "do_analyze": cfg["verify"]["do_analyze"],
            "retry_budget": cfg["verify"]["retry_budget"],
            "soc": cfg["npu"]["soc"],
        }.items()}, **(options or {})}
        if not opts["do_convert"]:
            raise ValueError("新用例需要先启用模型转换，才能生成 ONNX")
        if opts["do_funcsim"] and not opts["do_atc"]:
            raise ValueError("指令仿真需要先启用 NPU 编译")
        from ..scenarios import select_scenarios
        opts["scenarios"] = select_scenarios(scenario_ids or [])
        opts["docker_image"] = cfg["npu"]["image"]
        job_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        job = Job(job_id=job_id, prompt=prompt, options=opts)
        self.jobs[job_id] = job
        self.store.emit(job_id, "job.submitted", {"prompt": prompt, "options": opts})
        if self.store._db is not None:
            self._write_q_put(
                "INSERT OR REPLACE INTO jobs(job_id, prompt, status, params, created_ts)"
                " VALUES(?,?,?,?,?)",
                (job_id, prompt, "running",
                 json.dumps({"options": opts}, ensure_ascii=False), job.created_ts))
        self.job_dir(job_id).mkdir(parents=True, exist_ok=True)
        self._tasks[job_id] = asyncio.create_task(self._run_job(job))
        return job_id

    async def cancel(self, job_id: str) -> tuple[bool, str]:
        job = self.jobs.get(job_id)
        if not job:
            return False, "job not found"
        if job.status not in ("running", "paused"):
            return False, f"job status is {job.status}"
        job.token.cancel()
        return True, "取消信号已发送"

    async def pause(self, job_id: str) -> tuple[bool, str]:
        job = self.jobs.get(job_id)
        if not job or job.status != "running":
            return False, "仅运行中任务可暂停"
        job.status = "paused"
        self.store.emit(job_id, "job.status", {"status": "paused"})
        self._persist_job(job)
        return True, "当前轮完成后挂起"

    async def resume(self, job_id: str) -> tuple[bool, str]:
        job = self.jobs.get(job_id)
        if not job or job.status != "paused":
            return False, "仅暂停任务可恢复"
        job.status = "running"
        self.store.emit(job_id, "job.status", {"status": "running"})
        self._persist_job(job)
        return True, "已恢复"

    async def delete(self, job_id: str) -> tuple[bool, str]:
        job = self.jobs.get(job_id)
        if not job:
            return False, "job not found"
        if job.status in ("running", "paused"):
            return False, "运行中任务拒删，请先取消"
        self._tasks.pop(job_id, None)
        self.jobs.pop(job_id, None)
        d = self.job_dir(job_id)
        residual = False
        if d.exists():
            import shutil
            shutil.rmtree(d, ignore_errors=True)
            residual = d.exists()  # docker root 产物删除失败 → 提示残留
        if self.store._db is not None:
            await self.store._db.execute("DELETE FROM jobs WHERE job_id=?", (job_id,))
            await self.store._db.execute("DELETE FROM cases WHERE job_id=?", (job_id,))
            await self.store._db.commit()
        if residual:
            return True, (f"已删除（部分 docker 产物权限不足未能清理: {d}，可用容器内 root 手动删）")
        return True, "已删除"

    async def rerun_case(self, job_id: str, case_id: str, from_stage: str | None = None,
                         prompt: str | None = None) -> tuple[bool, str]:
        job = self.jobs.get(job_id)
        if not job:
            return False, "job not found"
        case = next((c for c in job.cases if c.case_id == case_id), None)
        if case is None:
            return False, "case not found"
        if job.status in ("running", "paused"):
            return False, "任务运行中不可重跑"
        if prompt is not None and from_stage and from_stage != STAGE_ORDER[0]:
            return False, "修改 Prompt 后须从头执行"
        if from_stage and from_stage not in STAGE_ORDER:
            return False, f"unknown stage {from_stage}"
        enabled = self._enabled_stages(job)
        if from_stage and from_stage not in {s["name"] for s in enabled}:
            return False, "该阶段未启用"
        if from_stage and any(case.stages.get(s["name"], {}).get("status") != "passed"
                              for s in enabled if STAGE_ORDER.index(s["name"]) < STAGE_ORDER.index(from_stage)):
            return False, "前置阶段未通过，请从更早的阶段重跑"
        self._start_execution(job)
        if from_stage and from_stage != STAGE_ORDER[0]:
            self._tasks[job_id] = asyncio.create_task(self._rerun_one(job, case, from_stage))
        else:
            self._archive_attempt(case)
            case.attempt += 1
            case.retry_used = 0
            case.last_error = ""
            case.ir = case.npu_report = case.compare_result = None
            case.stages.clear()
            case.status = "running"
            prompt_changed = prompt is not None and prompt != (case.rebuild_prompt or case.intent)
            if prompt_changed:
                case.rebuild_prompt = prompt
                job.coverage = {}
                job.supplement = {}
                self._persist_job(job)
            self.store.emit(job_id, "case.restarted", {
                "clear_coverage": prompt_changed,
                "attempt": case.attempt, "stages": STAGE_ORDER, "retry_used": 0,
                "rebuild_prompt": case.rebuild_prompt or case.intent,
                "previous_prompt": case.history[case.attempt - 1]["prompt"],
            }, case_id=case_id)
            self.persist_case(case)
            self._tasks[job_id] = asyncio.create_task(self._run_job(job, [case]))
        return True, "已从头调度用例" if not from_stage or from_stage == STAGE_ORDER[0] else "重跑已调度"

    def _start_execution(self, job: Job):
        job.token = CancelToken()
        job.status = "running"
        job.verdict = {}
        self.store.emit(job.job_id, "job.status", {"status": "running", "clear_verdict": True})
        self._persist_job(job)

    @staticmethod
    def _archive_attempt(case: Case):
        case.history[case.attempt] = {
            "prompt": case.rebuild_prompt or case.intent, "status": case.status,
            "stages": {name: dict(info) for name, info in case.stages.items()},
        }

    @staticmethod
    def _unique_name(base: str, used: set[str]) -> str:
        name = base
        suffix = 2
        while name.casefold() in used:
            name = f"{base}-{suffix}"
            suffix += 1
        used.add(name.casefold())
        return name

    def _append_cases(self, job: Job, candidates: list[dict]) -> list[str]:
        if job.status in ("running", "paused"):
            raise ValueError("请等待当前任务执行结束")
        seq = max((c.seq for c in job.cases), default=-1) + 1
        used = {c.name.casefold() for c in job.cases}
        cases = []
        for offset, item in enumerate(candidates):
            scenario = item.get("scenario", "")
            base = item.get("display_name") or (f"{scenario} · {item['name']}" if scenario else item["name"])
            cases.append(Case(
                case_id=f"{job.job_id}-m{uuid.uuid4().hex[:12]}",
                job_id=job.job_id, name=self._unique_name(base, used), intent=item["intent"],
                task=item["task"] or item["name"], scenario=scenario,
                rebuild_prompt=item["rebuild_prompt"], seq=seq + offset,
            ))
        self._start_execution(job)
        job.cases.extend(cases)
        job.supplement = {}
        for case in cases:
            self._emit_case_created(case)
        self._tasks[job.job_id] = asyncio.create_task(self._run_job(job, cases))
        return [case.case_id for case in cases]

    async def add_task(self, job_id: str, name: str, intent: str) -> str:
        return self._append_cases(self.jobs[job_id], [
            {"name": name, "intent": intent, "task": name, "rebuild_prompt": intent},
        ])[0]

    @staticmethod
    def _plan_revision(job: Job) -> list:
        return [(c.case_id, c.rebuild_prompt or c.intent) for c in job.cases]

    async def preview_supplement(self, job_id: str, prompt: str) -> dict:
        from ..stages.plan import plan_supplement
        job = self.jobs[job_id]
        if job.status in ("running", "paused"):
            raise ValueError("请等待当前任务执行结束")
        revision = self._plan_revision(job)
        try:
            candidates = await plan_supplement(self, job, prompt)
        except Exception as exc:
            raise RuntimeError("用例补充规划失败，请检查 LLM 配置后重试") from exc
        if self.jobs.get(job_id) is not job or revision != self._plan_revision(job):
            raise ValueError("用例计划已更新，请重新生成候选用例")
        used = {c.name.casefold() for c in job.cases}
        for item in candidates:
            item["scenario"] = "用例补充"
            item["display_name"] = self._unique_name(f"用例补充 · {item['name']}", used)
        token = uuid.uuid4().hex
        job.supplement = {"token": token, "revision": revision, "candidates": candidates}
        return {"token": token, "candidates": candidates}

    async def apply_supplement(self, job_id: str, token: str, indexes: list[int]) -> list[str]:
        job = self.jobs[job_id]
        preview = job.supplement
        if preview.get("token") != token or preview.get("revision") != self._plan_revision(job):
            raise ValueError("候选用例预览已失效，请重新生成")
        candidates = preview["candidates"]
        if not indexes or any(i < 0 or i >= len(candidates) for i in indexes):
            raise ValueError("请选择有效的候选用例")
        return self._append_cases(job, [candidates[i] for i in sorted(set(indexes))])

    async def analyze_coverage(self, job_id: str) -> dict:
        from ..llm.jsonl import extract_json
        job = self.jobs[job_id]
        if not job.cases:
            raise ValueError("尚无用例可供分析")
        revision = self._plan_revision(job)
        case_ids = [c.case_id for c in job.cases]
        plan = [{"task": c.task or c.name, "name": c.name, "intent": c.intent,
                 "spec": c.rebuild_prompt} for c in job.cases]
        async with self.pools.llm:
            answer = await asyncio.wait_for(self.llm.chat([
                {"role": "system", "content": (
                    "评审 NPU 测试计划是否覆盖原始需求。逐条对照验证目标、算子、参数枚举、"
                    "输入形状和边界，只列与原需求有关的缺口，区分已覆盖与信息不足。"
                    "评审计划覆盖，不能据此推断执行通过。只输出 JSON："
                    '{"summary":"简短结论","covered":["覆盖项"],'
                    '"gaps":["缺口"],"suggestions":["可补充的子任务"]}'
                )},
                {"role": "user", "content": json.dumps(
                    {"requirement": job.prompt, "plan": plan}, ensure_ascii=False)},
            ]), timeout=120)
        result = extract_json(answer)
        if not isinstance(result, dict) or not isinstance(result.get("summary"), str):
            raise RuntimeError("完备度分析未返回有效结论")
        report = {"summary": result["summary"], "case_ids": case_ids}
        for key in ("covered", "gaps", "suggestions"):
            items = result.get(key)
            if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
                raise RuntimeError("完备度分析返回格式不完整")
            report[key] = items
        if revision != self._plan_revision(job) or self.jobs.get(job_id) is not job:
            raise ValueError("用例计划已更新，请重新分析完备度")
        job.coverage = report
        self.store.emit(job_id, "job.coverage", report)
        self._persist_job(job)
        return report

    def _emit_case_created(self, case: Case):
        self.store.emit(case.job_id, "case.created", {
            "case_id": case.case_id, "name": case.name, "intent": case.intent,
            "seq": case.seq, "rebuild_prompt": case.rebuild_prompt, "task": case.task,
            "scenario": case.scenario,
        }, case_id=case.case_id)
        self.persist_case(case)

    # ---------- 落盘 ----------
    def job_dir(self, job_id: str) -> Path:
        return JOBS_DIR / job_id

    def case_dir(self, job: Job, case: Case, attempt: int | None = None) -> Path:
        number = case.attempt if attempt is None else attempt
        return self.job_dir(job.job_id) / "cases" / case.case_id / f"attempt_{number}"

    def _persist_job(self, job: Job):
        if self.store._db is None:
            return
        row = (job.status,
               json.dumps({"options": job.options, "stats": job.stats,
                           "verdict": job.verdict, "coverage": job.coverage, "prompt": job.prompt}, ensure_ascii=False),
               job.job_id)
        self._write_q_put("UPDATE jobs SET status=?, params=? WHERE job_id=?", row)

    def _write_q_put(self, sql: str, args: tuple):
        try:
            fut = asyncio.ensure_future(self._db_write(sql, args))
            def _cb(f):
                if f.cancelled():
                    return
                exc = f.exception()
                if exc and not isinstance(exc, asyncio.CancelledError):
                    print("db write error:", exc)
            fut.add_done_callback(_cb)
        except RuntimeError:
            pass

    async def _db_write(self, sql: str, args: tuple):
        if self.store._db is not None:
            await self.store._db.execute(sql, args)
            await self.store._db.commit()

    def persist_case(self, case: Case):
        if self.store._db is None:
            return
        self._write_q_put(
            "INSERT INTO cases(case_id, job_id, name, intent, status, attempt, seq,"
            " rebuild_prompt) VALUES(?,?,?,?,?,?,?,?)"
            " ON CONFLICT(case_id) DO UPDATE SET status=excluded.status,"
            " attempt=excluded.attempt, rebuild_prompt=excluded.rebuild_prompt",
            (case.case_id, case.job_id, case.name, case.intent, case.status,
             case.attempt, case.seq, case.rebuild_prompt))

    # ---------- 执行 ----------
    async def _run_job(self, job: Job, cases: list[Case] | None = None):
        try:
            if cases is None:
                if job.token.cancelled:
                    await self._finish(job)
                    return
                await self._stage_plan(job)
                cases = job.cases
            await asyncio.gather(*(self._run_case(job, case) for case in cases))
            if (job.options.get("do_analyze", True) and job.status == "running"
                    and not job.token.cancelled):
                await self._stage_analyze(job)
            await self._finish(job)
        except asyncio.CancelledError:
            pass
        except Exception as e:  # noqa: BLE001 — job 级兜底
            import traceback
            traceback.print_exc()
            self.store.emit(job.job_id, "job.failed", {"error": str(e)})
            job.status = "failed"
            self._persist_job(job)
        finally:
            self._tasks.pop(job.job_id, None)

    async def _stage_plan(self, job: Job):
        from ..stages.plan import run_plan
        self.store.emit(job.job_id, "stage.started", {"stage": "plan"})
        t0 = time.time()
        try:
            cases = await run_plan(self, job)
            job.cases = cases
            used: set[str] = set()
            for c in cases:
                base = f"{c.scenario} · {c.name}" if c.scenario else c.name
                c.name = self._unique_name(base, used)
                self._emit_case_created(c)
            self.store.emit(job.job_id, "stage.completed",
                            {"stage": "plan", "summary": {"cases": len(cases)},
                             "elapsed_s": round(time.time() - t0, 1)})
            self._persist_job(job)
        except Exception as e:  # noqa: BLE001
            self.store.emit(job.job_id, "stage.failed",
                            {"stage": "plan", "error": str(e)[:500]}, stage="plan")

    async def _stage_analyze(self, job: Job):
        from ..stages.analyze import run_analyze
        self.store.emit(job.job_id, "stage.started", {"stage": "analyze"})
        t0 = time.time()
        try:
            verdict = await run_analyze(self, job)
            job.verdict = verdict
            self.store.emit(job.job_id, "job.analyze.completed", verdict)
            self.store.emit(job.job_id, "stage.completed",
                            {"stage": "analyze", "summary": {"category": verdict.get("category")},
                             "elapsed_s": round(time.time() - t0, 1)})
        except Exception as e:  # noqa: BLE001
            self.store.emit(job.job_id, "stage.failed",
                            {"stage": "analyze", "error": str(e)[:500]}, stage="analyze")

    def _enabled_stages(self, job: Job) -> list[dict]:
        return [s for s in CASE_STAGES
                if job.options.get(STAGE_OPT[s["name"]], True)
                and (s["name"] != "compare" or job.options.get("do_golden", True))]

    async def _run_case(self, job: Job, case: Case):
        stages = self._enabled_stages(job)
        case.status = "running"
        self.persist_case(case)
        budget = job.options.get("retry_budget", 3)
        while True:
            failed_stage = await self._run_chain(job, case, stages)
            if failed_stage is None:
                case.status = "passed"
                break
            stage_def, err = failed_stage
            if job.token.cancelled:
                case.status = "cancelled"
                if case.stages.get(stage_def["name"]):
                    case.stages[stage_def["name"]]["status"] = "cancelled"
                break
            if stage_def["triage"] != "generator_fault" or case.retry_used >= budget:
                case.status = "cancelled" if job.token.cancelled else "failed"
                case.stages[stage_def["name"]]["status"] = \
                    "cancelled" if job.token.cancelled else "failed"
                break
            # 回炉：错误注入重新生成，产物不覆盖（attempt 目录隔离）
            self._archive_attempt(case)
            case.history[case.attempt]["status"] = "failed"
            case.retry_used += 1
            case.attempt += 1
            case.last_error = f"在 {stage_def['name']} 阶段失败: {err[:400]}"
            case.ir = case.npu_report = case.compare_result = None
            case.stages.clear()
            self.store.emit(job.job_id, "case.retry",
                            {"attempt": case.attempt, "budget_left": budget - case.retry_used,
                             "error": err[:300], "from_stage": stage_def["name"]},
                            case_id=case.case_id)
            case.status = "running"
            self.persist_case(case)
        self.store.emit(job.job_id, "case.completed",
                        {"status": case.status, "attempt": case.attempt,
                         "retry_used": case.retry_used}, case_id=case.case_id)
        self.persist_case(case)

    async def _run_chain(self, job: Job, case: Case, stages: list[dict]) -> tuple[dict, str] | None:
        for s in stages:
            if job.token.cancelled:
                return s, "cancelled"
            while job.status == "paused":  # 暂停：stage 边界等待
                await asyncio.sleep(0.5)
                if job.token.cancelled:
                    return s, "cancelled"
            name = s["name"]
            impl = self._stage_impls.get(name)
            if impl is None:
                case.stages[name] = {"status": "skipped", "summary": "未注册"}
                continue
            self.store.emit(job.job_id, "stage.started",
                            {"stage": name, "attempt": case.attempt},
                            case_id=case.case_id, stage=name)
            t0 = time.time()
            try:
                async def _run():
                    return await impl(self, job, case)
                if s["pool"]:
                    sem = getattr(self.pools, s["pool"])
                    async with sem:
                        result = await asyncio.wait_for(_run(), timeout=s["timeout_s"])
                else:
                    result = await asyncio.wait_for(_run(), timeout=s["timeout_s"])
                case.stages[name] = {"status": "passed",
                                     "summary": result or {},
                                     "attempt": case.attempt,
                                     "elapsed_s": round(time.time() - t0, 1)}
                self.store.emit(job.job_id, "stage.completed",
                                {"stage": name, "summary": result or {},
                                 "elapsed_s": round(time.time() - t0, 1)},
                                case_id=case.case_id, stage=name)
            except asyncio.TimeoutError:
                case.stages[name] = {"status": "failed", "error": "timeout",
                                     "attempt": case.attempt,
                                     "elapsed_s": s["timeout_s"]}
                self.store.emit(job.job_id, "stage.failed",
                                {"stage": name, "error": f"timeout after {s['timeout_s']}s",
                                 "triage": s["triage"]},
                                case_id=case.case_id, stage=name)
                return s, "timeout"
            except asyncio.CancelledError:
                # 任务取消传播到本协程：不再向上抛（gather 会把它变成 job 级异常），
                # 走 case 级 cancelled 收尾
                case.stages[name] = {"status": "cancelled", "attempt": case.attempt}
                self.store.emit(job.job_id, "stage.failed",
                                {"stage": name, "error": "cancelled", "triage": "cancelled"},
                                case_id=case.case_id, stage=name)
                return s, "cancelled"
            except Exception as e:  # noqa: BLE001
                case.stages[name] = {"status": "failed", "error": str(e)[:500],
                                     "attempt": case.attempt,
                                     "elapsed_s": round(time.time() - t0, 1)}
                self.store.emit(job.job_id, "stage.failed",
                                {"stage": name, "error": str(e)[:500],
                                 "triage": s["triage"]},
                                case_id=case.case_id, stage=name)
                return s, str(e)
        return None

    async def _rerun_one(self, job: Job, case: Case, from_stage: str):
        """Compatibility path for existing API clients that request a partial rerun."""
        try:
            stages = [s for s in self._enabled_stages(job)
                      if STAGE_ORDER.index(s["name"]) >= STAGE_ORDER.index(from_stage)]
            case.status = "running"
            for stage in stages:
                case.stages.pop(stage["name"], None)
            self.store.emit(job.job_id, "case.restarted",
                            {"attempt": case.attempt, "stages": [s["name"] for s in stages]},
                            case_id=case.case_id)
            self.persist_case(case)
            failed = await self._run_chain(job, case, stages)
            case.status = "cancelled" if job.token.cancelled else "failed" if failed else "passed"
            self.store.emit(job.job_id, "case.completed",
                            {"status": case.status, "attempt": case.attempt,
                             "retry_used": case.retry_used}, case_id=case.case_id)
            self.persist_case(case)
            if job.options.get("do_analyze", True) and not job.token.cancelled:
                await self._stage_analyze(job)
            await self._finish(job)
        except Exception as e:
            job.status = "failed"
            self.store.emit(job.job_id, "job.failed", {"error": str(e)[:300]})
            self._persist_job(job)
        finally:
            self._tasks.pop(job.job_id, None)

    async def _finish(self, job: Job):
        total = len(job.cases)
        passed = sum(1 for c in job.cases if c.status == "passed")
        job.stats = {
            "total": total, "passed": passed,
            "failed": total - passed - sum(1 for c in job.cases if c.status == "cancelled"),
            "duration_s": round(time.time() - job.created_ts, 1),
            "verdict": job.verdict.get("category", ""),
        }
        if job.token.cancelled:
            job.status = "cancelled"
        elif all(c.status == "passed" for c in job.cases) and job.cases:
            job.status = "completed"
        else:
            job.status = "completed"  # 有失败用例但任务正常收尾（保留现场）
        self.store.emit(job.job_id, "job.completed", {**job.stats, "status": job.status})
        self._persist_job(job)
        self._tasks.pop(job.job_id, None)

    # ---------- 查询 ----------
    async def list_jobs(self, status: str | None = None, q: str | None = None):
        out = []
        for job in sorted(self.jobs.values(), key=lambda j: -j.created_ts):
            if status and job.status != status:
                continue
            if q and q.lower() not in job.prompt.lower():
                continue
            total = len(job.cases)
            passed = sum(1 for c in job.cases if c.status == "passed")
            out.append({
                "job_id": job.job_id, "prompt": job.prompt[:120],
                "status": job.status, "created_ts": job.created_ts,
                "total_cases": total, "passed_cases": passed,
                "verdict": job.verdict.get("category", ""),
            })
        return out

    async def job_snapshot(self, job_id: str) -> dict | None:
        job = self.jobs.get(job_id)
        if job is None:
            return None
        return {
            "job_id": job.job_id, "prompt": job.prompt, "status": job.status,
            "options": job.options, "created_ts": job.created_ts,
            "stats": job.stats, "verdict": job.verdict, "coverage": job.coverage,
            "last_event_id": self.store.last_id,
            "cases": [{
                "case_id": c.case_id, "name": c.name, "intent": c.intent,
                "seq": c.seq, "status": c.status, "attempt": c.attempt,
                "task": c.task, "scenario": c.scenario, "history": c.history,
                "rebuild_prompt": c.rebuild_prompt or c.intent,
                "retry_used": c.retry_used,
                "stages": c.stages,
            } for c in job.cases],
        }

    async def stage_detail(self, job_id: str, case_id: str, stage: str,
                           attempt: int | None = None) -> dict | None:
        job = self.jobs.get(job_id)
        if not job:
            return None
        case = next((c for c in job.cases if c.case_id == case_id), None)
        if case is None or stage not in STAGE_ORDER:
            return None
        stages = case.stages
        if attempt is not None and attempt != case.attempt:
            old = case.history.get(attempt)
            if old is None:
                return None
            stages = old["stages"]
        # atc_compile/funcsim 的产物都在 npu/ 目录（oneclick workspace）
        sub = "npu" if stage in ("atc_compile", "funcsim") else stage
        d = self.case_dir(job, case, attempt) / sub
        files = []
        if d.exists():
            for f in sorted(d.rglob("*")):
                if f.is_file():
                    rel = str(f.relative_to(self.job_dir(job_id)))
                    entry = {"path": rel, "size": f.stat().st_size}
                    kind = _artifact_kind(f.name, rel)
                    if kind:
                        entry["kind"] = kind
                    files.append(entry)
        return {"stage": stage, "dir": str(d),
                "info": stages.get(stage, {}), "files": files}

    # ---------- 恢复 ----------
    async def recover_on_startup(self):
        """重启后从事件历史重建 jobs/cases（事件溯源：events 表即唯一事实）。

        恢复层级：jobs 表给 job 骨架 → 事件回放补 cases/stages/stats/verdict。
        重建后 running/paused → interrupted（产物保留，单 case 可重跑）。
        """
        if self.store._db is None:
            return
        async with self.store._db.execute(
                "SELECT job_id, prompt, status, params, created_ts FROM jobs") as cur:
            rows = await cur.fetchall()
        for job_id, prompt, status, params, created_ts in rows:
            try:
                params_d = json.loads(params) if isinstance(params, str) else (params or {})
            except (ValueError, TypeError):
                params_d = {}
            job = Job(job_id=job_id, prompt=prompt,
                      status=status if status not in ("running", "paused") else "interrupted",
                      options=params_d.get("options", {}),
                      created_ts=created_ts)
            job.stats = params_d.get("stats", {})
            job.verdict = params_d.get("verdict", {})
            job.coverage = params_d.get("coverage", {})
            # 事件回放补 case 级状态
            evs = await self.store.query_events(
                "SELECT id, ts, job_id, case_id, stage, type, payload FROM events"
                " WHERE job_id=? ORDER BY id ASC", (job_id,))
            case_map: dict[str, Case] = {}
            order: list[str] = []
            # cases 表兜底：旧版事件 payload 不含 rebuild_prompt 时从表列恢复
            async with self.store._db.execute(
                    "SELECT case_id, rebuild_prompt FROM cases WHERE job_id=?",
                    (job_id,)) as cur:
                saved_rp = {r[0]: (r[1] or "") for r in await cur.fetchall()}
            for ev in evs:
                p = ev.payload
                if ev.type == "case.created":
                    cid = p["case_id"]
                    c = Case(case_id=cid, job_id=job_id, name=p["name"],
                             intent=p["intent"], seq=p.get("seq", 0), task=p.get("task", ""),
                             scenario=p.get("scenario", ""),
                             rebuild_prompt=p.get("rebuild_prompt")
                             or saved_rp.get(cid, ""))
                    case_map[cid] = c
                    order.append(c.case_id)
                elif ev.type == "stage.started" and ev.case_id in case_map:
                    c = case_map[ev.case_id]
                    c.status = "running"
                    c.stages[ev.stage or p.get("stage")] = {"status": "running"}
                elif ev.type == "case.restarted" and ev.case_id in case_map:
                    c = case_map[ev.case_id]
                    if p["attempt"] > c.attempt:
                        self._archive_attempt(c)
                        if "previous_prompt" in p:
                            c.history[c.attempt]["prompt"] = p["previous_prompt"]
                    c.status, c.attempt = "running", p["attempt"]
                    c.rebuild_prompt = p.get("rebuild_prompt", c.rebuild_prompt)
                    c.retry_used = p.get("retry_used", c.retry_used)
                    for stage in p["stages"]:
                        c.stages.pop(stage, None)
                elif ev.type == "stage.completed" and ev.case_id in case_map:
                    case_map[ev.case_id].stages[ev.stage or p.get("stage")] = {
                        "status": "passed", "summary": p.get("summary", {}),
                        "elapsed_s": p.get("elapsed_s")}
                elif ev.type == "stage.failed" and ev.case_id in case_map:
                    case_map[ev.case_id].stages[ev.stage or p.get("stage")] = {
                        "status": p.get("triage") == "cancelled" and "cancelled" or "failed",
                        "error": p.get("error", ""), "elapsed_s": p.get("elapsed_s")}
                elif ev.type == "case.retry" and ev.case_id in case_map:
                    c = case_map[ev.case_id]
                    self._archive_attempt(c)
                    c.history[c.attempt]["status"] = "failed"
                    c.attempt = max(c.attempt, p.get("attempt", c.attempt))
                    c.retry_used += 1
                    c.stages.clear()
                elif ev.type == "case.completed" and ev.case_id in case_map:
                    c = case_map[ev.case_id]
                    c.status = p["status"]
                    c.attempt = max(c.attempt, p.get("attempt", c.attempt))
                    c.retry_used = max(c.retry_used, p.get("retry_used", 0))
            job.cases = [case_map[cid] for cid in order]
            used_names: set[str] = set()
            for case in job.cases:
                case.name = self._unique_name(case.name, used_names)
            for c in job.cases:
                if c.status == "running":
                    c.status = "interrupted"
                c.ir = None
                c.npu_report = None
                c.compare_result = None
            if job.status in ("running", "paused"):
                self.store.emit(job_id, "job.interrupted", {})
                self._write_q_put(
                    "UPDATE jobs SET status='interrupted' WHERE job_id=?", (job_id,))
                self._write_q_put(
                    "UPDATE cases SET status='interrupted' WHERE job_id=? AND status='running'",
                    (job_id,))
            self.jobs[job_id] = job

    async def shutdown(self):
        for job in self.jobs.values():
            if job.status in ("running", "paused"):
                job.token.cancel()
        for t in list(self._tasks.values()):
            t.cancel()
        for t in list(self._tasks.values()):
            try:
                await asyncio.wait_for(t, timeout=5)
            except (asyncio.TimeoutError, asyncio.CancelledError, Exception):  # noqa: BLE001
                pass


STAGE_OPT = {"generate": "do_convert", "ir_check": "do_convert",
             "onnx_build": "do_convert", "golden": "do_golden",
             "atc_compile": "do_atc", "funcsim": "do_funcsim",
             "compare": "do_funcsim"}  # stage 名 → options 开关键
