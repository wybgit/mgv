"""JobManager + CaseRunner：执行模型核心。

stage 链（case 级 7 节点）+ job 级 plan/analyze。
失败分诊：generator_fault → 回炉（预算内）；tool_fault/suspected_defect → 保留现场。
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import time
import uuid
from dataclasses import asdict, dataclass, field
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


class JobCancelled(Exception):
    """The user cancelled this job through its cancellation token."""


class HarnessRoundTimedOut(Exception):
    """The campaign was interrupted and can resume the same round."""


class CancelToken:
    def __init__(self):
        self.event = asyncio.Event()
        self.containers: set[str] = set()

    def cancel(self):
        self.event.set()

    @property
    def cancelled(self) -> bool:
        return self.event.is_set()


    async def run(self, operation):
        """Cancel an operation even while it is waiting for a resource slot."""
        work = asyncio.create_task(operation)
        stop = asyncio.create_task(self.event.wait())
        try:
            done, _ = await asyncio.wait((work, stop), return_when=asyncio.FIRST_COMPLETED)
            if stop in done:
                raise JobCancelled()
            return work.result()
        finally:
            for task in (work, stop):
                if not task.done():
                    task.cancel()
            await asyncio.gather(work, stop, return_exceptions=True)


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
    harness_spec: dict | None = None
    harness_round: int | None = None
    history: dict[int, dict] = field(default_factory=dict)
    last_error: str = ""  # 回炉注入的上一轮错误
    ir: dict | None = None  # 生成后缓存（进程内）
    npu_report: dict | None = None
    compare_result: dict | None = None
    archive_seed: int | None = None
    archive_execution: dict | None = None
    archive_failure_files: list[str] = field(default_factory=list)
    contract: dict | None = None


@dataclass
class Job:
    job_id: str
    prompt: str
    status: str = "running"  # ready/running/paused/completed/failed/cancelled/interrupted
    options: dict = field(default_factory=dict)
    created_ts: float = field(default_factory=time.time)
    stats: dict = field(default_factory=dict)
    cases: list[Case] = field(default_factory=list)
    verdict: dict = field(default_factory=dict)
    execution_error: str = ""
    analysis_status: str = "pending"
    analysis_error: str = ""
    coverage: dict = field(default_factory=dict)
    supplement: dict = field(default_factory=dict)
    harness_progress: dict = field(default_factory=dict)
    archive_cases: list[dict] = field(default_factory=list)
    review_plan: list[dict] = field(default_factory=list)
    token: CancelToken = field(default_factory=CancelToken)
    inter_round_stop: CancelToken = field(default_factory=CancelToken)


class JobManager:
    def __init__(self, store: EventStore, llm, tool):
        self.store = store
        self.llm = llm
        self.tool = tool
        self.pools = ResourcePools()
        self.jobs: dict[str, Job] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._analysis_tasks: dict[str, asyncio.Task] = {}
        self._db_writes: set[asyncio.Task] = set()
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
        return await self._submit(prompt, options, scenario_ids)

    async def revise_plan(self, job_id: str, instruction: str, *, replace_prompt: bool = False) -> str:
        original = self.jobs[job_id]
        allowed = {"completed", "failed", "cancelled"}
        if replace_prompt:
            allowed.update({"interrupted", "review"})
        if original.status not in allowed:
            raise ValueError("请等待原任务结束后再提交")
        if "harness" in original.options or original.options.get("model_source"):
            raise ValueError("规格泛化任务可在执行总览追加参数范围")
        options = {key: value for key, value in original.options.items() if key in {
            "do_convert", "do_golden", "do_atc", "do_funcsim", "do_analyze",
            "retry_budget", "soc", "precision", "scenarios", "use_platform_profile", "seed_reference", "use_knowledge_base",
            "review_before_run",
            "mode", "agent_backend", "max_discussion_rounds", "force_discussion", "batch_limit",
        }}
        if original.options.get("strict_soc"):
            options["use_platform_profile"] = True
        options["parent_job_id"] = job_id
        if replace_prompt:
            options["continuous"] = original.options.get("continuous", False)
            return await self._submit(instruction, options)
        cases = "\n".join(f"- {case.name}：{case.intent[:300]}" for case in original.cases[:16])
        prompt = f"原始需求：{original.prompt}\n已有拆解摘要：\n{cases}\n用户的重新拆解要求：{instruction}"
        return await self._submit(prompt, options)

    async def submit_harness(self, prompt: str, config: dict, options: dict) -> str:
        return await self._submit(prompt, options, harness=config)

    async def submit_prepared_model(self, prompt: str, options: dict, source: dict, directory: Path) -> str:
        return await self._submit(prompt, options, prepared=(source, directory))

    async def restore_case_archive(self, project, definitions, directory, origin, model_source, local_options):
        for job in self.jobs.values():
            if job.options.get("case_archive") == origin:
                return job.job_id, False
        options = {**local_options, "case_archive": origin,
                   "archived_environment": project.environment.model_dump(mode="json") if project.environment else None}
        if model_source is not None:
            options.update(model_source=model_source, retry_budget=0)
        job_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        base_cases = [{
            **item.model_dump(exclude={"case_id", "seq", "seed", "execution", "dsl_sha256", "failure_files"}),
            "case_id": f"{job_id}-c{seq}", "seq": seq,
            "archive_seed": item.seed, "archive_execution": item.execution,
            "archive_failure_files": item.failure_files,
        } for seq, item in enumerate(definitions)]
        job = Job(job_id=job_id, prompt=project.prompt, status="ready", options=options,
                  archive_cases=base_cases, cases=[Case(job_id=job_id, **item) for item in base_cases])
        target = self.job_dir(job_id)
        target.mkdir(parents=True, exist_ok=False)
        try:
            for item, case in zip(definitions, job.cases):
                case_dir = target / "archive" / case.case_id
                if item.failure_files or item.seed is not None:
                    case_dir.mkdir(parents=True)
                if item.seed is not None:
                    (directory / "cases" / item.case_id / "ir.json").replace(case_dir / "ir.json")
                if item.failure_files:
                    (directory / "cases" / item.case_id / "prior-evidence").replace(case_dir / "prior-evidence")
            if model_source is not None:
                (directory / "model-source").replace(target / "model-source")
            await self._db_write(
                "INSERT INTO jobs(job_id, prompt, status, params, created_ts) VALUES(?,?,?,?,?)",
                (job_id, job.prompt, job.status, self._job_params(job), job.created_ts))
        except Exception:
            shutil.rmtree(target, ignore_errors=True)
            raise
        self.jobs[job_id] = job
        return job_id, True

    def run_case_archive(self, job_id):
        job = self.jobs[job_id]
        if (job.status in {"running", "paused"} or not job.archive_cases
                or job_id in self._tasks or job_id in self._analysis_tasks):
            raise ValueError("请等待当前任务执行和分析结束")
        cases = [case for case in job.cases if case.status in {"pending", "interrupted"}]
        if not cases:
            raise ValueError("没有待执行的用例")
        self._start_execution(job)
        for case in cases:
            if case.status == "interrupted":
                self._restart_case(job, case)
        self._tasks[job_id] = asyncio.create_task(self._run_job(job, cases))

    def approve_plan(self, job_id, selections):
        job = self.jobs[job_id]
        if job.status != "review" or job_id in self._tasks:
            raise ValueError("当前任务没有待审批的测试计划")
        by_id = {item["case_id"]: item for item in job.review_plan}
        edits = {item["case_id"]: item for item in selections}
        if not edits or len(edits) != len(selections) or not edits.keys() <= by_id.keys():
            raise ValueError("请选择当前计划中的用例")
        job.review_plan = [
            {**item, **edits[item["case_id"]], "harness_round": 1 if job.options.get("continuous") else None}
            for item in job.review_plan if item["case_id"] in edits
        ]
        job.cases = [Case(job_id=job_id, **item) for item in job.review_plan]
        job.options["plan_approved"] = True
        self._start_execution(job)
        for case in job.cases:
            self._emit_case_created(case)
        self._tasks[job_id] = asyncio.create_task(self._run_job(job, None if job.options.get("continuous") else job.cases))

    async def _submit(self, prompt: str, options: dict | None = None,
                      scenario_ids: list[str] | None = None, *, harness: dict | None = None,
                      prepared: tuple[dict, Path] | None = None) -> str:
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
            raise ValueError("新用例需要启用生成 ONNX")
        if opts.get("mode") == "full_auto":
            opts["review_before_run"] = False
            if opts.get("force_discussion") is None:
                opts["force_discussion"] = cfg["verify"]["force_discussion"] is True
            if opts.get("max_discussion_rounds", 3) not in (1, 2, 3):
                raise ValueError("讨论轮数须在 1 至 3 之间")
        if opts["do_funcsim"] and not opts["do_atc"]:
            raise ValueError("指令仿真需要先启用模型转换")
        if opts.get("continuous"):
            if not all(opts[key] for key in ("do_convert", "do_golden", "do_atc", "do_funcsim")):
                raise ValueError("持续泛化需要启用生成 ONNX、Golden 推理、模型转换和指令仿真")
            opts["use_platform_profile"] = True
        from ..scenarios import list_scenarios, scenario_matches, select_scenarios
        if harness is None and opts.get("use_knowledge_base"):
            opts["knowledge_candidates"] = [
                s for s in list_scenarios()
                if scenario_matches(s, target=opts.get("soc"), operators=s.get("operators") or ())
            ]
            opts["scenarios"] = []
        elif harness is None and not opts.get("parent_job_id"):
            scenarios = select_scenarios(scenario_ids or [])
            incompatible = [s["name"] for s in scenarios
                            if not scenario_matches(s, target=opts.get("soc"), operators=s.get("operators") or ())]
            if incompatible:
                raise ValueError("所选子场景与当前平台或规划模式不匹配：" + "、".join(incompatible))
            opts["scenarios"] = scenarios
        else:
            opts.setdefault("scenarios", [])
        if prepared is not None:
            opts.update(model_source=prepared[0], retry_budget=0)
        if harness is not None:
            opts["harness"] = {**harness, "retention": "all"}
            opts["docker_image"] = opts.get("docker_image") or cfg["npu"]["image"]
            if opts["do_atc"] and not opts.get("docker_image_id"):
                from ..tools.mindcmd_adapter import ToolError, resolve_image

                try:
                    opts["docker_image_id"] = await resolve_image(opts["docker_image"])
                except ToolError as exc:
                    raise ValueError(f"Docker 镜像 {opts['docker_image']} 不可用：{exc}") from exc
        else:
            opts.pop("harness", None)
            opts.pop("harness_pair", None)
            opts.pop("harness_targets", None)
            explicit_image = opts.get("docker_image") if prepared or opts.get("seed_reference") else None
            opts["docker_image"] = explicit_image or cfg["npu"]["image"]
            if opts.get("use_platform_profile") and opts["do_atc"] and not prepared and not explicit_image:
                profile = cfg["npu"]["profiles"].get(opts["soc"])
                if profile is None:
                    raise ValueError("所选目标没有验证档案")
                from ..tools.mindcmd_adapter import ToolError, resolve_image

                try:
                    opts["docker_image_id"] = await resolve_image(profile["image"])
                except ToolError as exc:
                    raise ValueError(f"平台镜像 {profile['image']} 不可用：{exc}") from exc
                opts.update(docker_image=profile["image"], strict_soc=True)
                if opts.get("precision") is None:
                    opts["precision"] = profile.get("precision", {})
        job_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        job = Job(job_id=job_id, prompt=prompt, options=opts)
        if prepared is not None:
            from shutil import copytree, rmtree

            copying = asyncio.create_task(asyncio.to_thread(copytree, prepared[1],
                                                            self.job_dir(job_id) / "model-source"))
            try:
                await asyncio.shield(copying)
            except asyncio.CancelledError:
                await asyncio.gather(copying, return_exceptions=True)
                rmtree(self.job_dir(job_id), ignore_errors=True)
                raise
            except OSError:
                rmtree(self.job_dir(job_id), ignore_errors=True)
                raise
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

    async def resume_harness(self, job_id: str) -> tuple[bool, str]:
        job = self.jobs.get(job_id)
        if not job or not ("harness" in job.options or job.options.get("continuous")):
            return False, "泛化任务不存在"
        if job.status != "interrupted" or job_id in self._tasks or job_id in self._analysis_tasks:
            return False, "仅中断且未在分析的泛化任务可继续"
        job.harness_progress.pop("stop_reason", None)
        self._start_execution(job)
        self._tasks[job_id] = asyncio.create_task(self._run_job(job))
        return True, "已从已保存的轮次继续执行"

    def stop_after_harness_round(self, job_id: str):
        job = self.jobs[job_id]
        if not ("harness" in job.options or job.options.get("continuous")) or job.status != "running":
            raise ValueError("仅执行中的泛化任务可在本轮结束后停止")
        job.harness_progress["stop_after_round"] = True
        job.inter_round_stop.cancel()
        self.store.emit(job_id, "harness.progress", dict(job.harness_progress))
        self._persist_job(job)

    async def extend_harness(self, job_id: str, sweep, max_cases: int):
        from ..harness.spec import enumerate_cases

        job = self.jobs[job_id]
        campaign = job.options.get("harness")
        if not campaign or job.status != "completed" or job_id in self._tasks or job_id in self._analysis_tasks:
            raise ValueError("仅已结束且未在分析的泛化任务可追加规格")
        if max_cases <= len(job.cases):
            raise ValueError("用例总上限必须大于已有用例数")
        candidates = await asyncio.to_thread(enumerate_cases, sweep, campaign.get("activation"))
        old_keys = {item.key for item in self._harness_candidates(job)}
        new_keys = {item.key for item in candidates}
        if old_keys - new_keys:
            raise ValueError("追加后的参数空间须包含已确认的原参数空间")
        if self.jobs.get(job_id) is not job or job.status != "completed" or job_id in self._analysis_tasks:
            raise ValueError("任务状态已变化，请刷新后重试")
        if len(new_keys) <= len(job.cases):
            raise ValueError("追加范围没有可执行的新组合")
        job.options["harness"] = {**campaign, "sweep": sweep.model_dump(mode="json"),
                                  "max_cases": max_cases, "max_rounds": None}
        job.harness_progress.pop("stop_reason", None)
        self._start_execution(job)
        self.store.emit(job_id, "harness.extended", {"campaign": job.options["harness"]})
        self._tasks[job_id] = asyncio.create_task(self._run_job(job))

    async def delete(self, job_id: str) -> tuple[bool, str]:
        job = self.jobs.get(job_id)
        if not job:
            return False, "job not found"
        if job.status in ("running", "paused") or job_id in self._tasks or job_id in self._analysis_tasks:
            return False, "任务正在执行或分析，请等待结束"
        self.jobs.pop(job_id, None)

        async def purge():
            directory = self.job_dir(job_id)
            image = job.options.get("docker_image_id") or job.options.get("docker_image")
            await asyncio.to_thread(self._delete_artifacts, directory, image)
            if self.store._db is not None:
                await asyncio.gather(*self._db_writes, return_exceptions=True)
                await self.store._write_q.join()
                await self.store._db.execute("DELETE FROM events WHERE job_id=?", (job_id,))
                await self.store._db.execute("DELETE FROM cases WHERE job_id=?", (job_id,))
                await self.store._db.execute("DELETE FROM jobs WHERE job_id=?", (job_id,))
                await self.store._db.commit()

        deletion = asyncio.create_task(purge())
        try:
            await asyncio.shield(deletion)
        except asyncio.CancelledError:
            try:
                await deletion
            except Exception:
                self.jobs[job_id] = job
            raise
        except Exception as exc:
            self.jobs[job_id] = job
            return False, f"任务未能删除，可重试。{exc}"
        return True, "已删除"

    @staticmethod
    def _delete_artifacts(directory: Path, image: str | None):
        if directory.is_symlink() or directory.resolve().parent != JOBS_DIR.resolve():
            raise ValueError("任务产物路径超出任务目录")
        if not directory.exists():
            return
        try:
            shutil.rmtree(directory)
        except PermissionError:
            if not image:
                raise
            # Repair access to directories created by the ATC container, confined to this task.
            subprocess.run([
                "docker", "run", "--rm", "--pull=never", "--network=none", "--user", "0:0",
                "--mount", f"type=bind,src={directory.resolve()},dst=/job",
                "--entrypoint", "/bin/sh", image, "-c",
                "find /job -xdev -type d -exec chmod a+rwx {} +",
            ], check=True, capture_output=True, timeout=60)
            shutil.rmtree(directory)

    async def rerun_case(self, job_id: str, case_id: str, from_stage: str | None = None,
                         prompt: str | None = None) -> tuple[bool, str]:
        job = self.jobs.get(job_id)
        if not job:
            return False, "job not found"
        case = next((c for c in job.cases if c.case_id == case_id), None)
        if case is None:
            return False, "case not found"
        if job.status in ("running", "paused") or job_id in self._analysis_tasks:
            return False, "任务正在执行或分析，请等待结束再重跑"
        if job.status == "interrupted" and (case.harness_spec is not None or job.options.get("continuous")):
            return False, "中断的泛化任务须先继续整个任务"
        if job.options.get("model_source") and (
                (prompt is not None and prompt != (case.rebuild_prompt or case.intent))
                or (from_stage and from_stage != STAGE_ORDER[0])):
            return False, "原样验证用例按原模型和原输入从头复现"
        if case.harness_spec is not None:
            if prompt is not None and prompt != (case.rebuild_prompt or case.intent):
                return False, "结构化泛化用例的规格固定，若要更改规格请新建泛化任务"
            if from_stage and from_stage != STAGE_ORDER[0]:
                return False, "泛化用例须从头复现"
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
            self._restart_case(job, case, prompt)
            self._tasks[job_id] = asyncio.create_task(self._run_job(job, [case]))
        return True, "已从头调度用例" if not from_stage or from_stage == STAGE_ORDER[0] else "重跑已调度"

    def _restart_case(self, job: Job, case: Case, prompt: str | None = None):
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
            case.archive_seed = None
            case.contract = None
            case.archive_execution = None
            job.coverage = {}
            job.supplement = {}
            self._persist_job(job)
        self.store.emit(job.job_id, "case.restarted", {
            "clear_coverage": prompt_changed,
            "attempt": case.attempt, "stages": STAGE_ORDER, "retry_used": 0,
            "rebuild_prompt": case.rebuild_prompt or case.intent,
            "previous_prompt": case.history[case.attempt - 1]["prompt"],
        }, case_id=case.case_id)
        self.persist_case(case)

    def _start_execution(self, job: Job):
        job.token = CancelToken()
        job.inter_round_stop = CancelToken()
        job.status = "running"
        job.execution_error = ""
        job.verdict = {}
        job.analysis_status = "pending"
        job.analysis_error = ""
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
        if "harness" in job.options or job.options.get("model_source"):
            raise ValueError("该任务的用例由已确认的规格或原始模型决定")
        if job.status in ("running", "paused", "review") or job.job_id in self._analysis_tasks:
            raise ValueError("请等待当前任务执行或分析结束")
        if job.status == "interrupted" and job.options.get("continuous"):
            raise ValueError("中断的泛化任务须先继续整个任务")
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
                rebuild_prompt=item["rebuild_prompt"], seq=seq + offset, contract=item.get("contract"),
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
        if "harness" in job.options or job.options.get("model_source"):
            raise ValueError("该任务的用例由已确认的规格或原始模型决定")
        if job.status in ("running", "paused", "review") or job_id in self._analysis_tasks:
            raise ValueError("请等待当前任务执行或分析结束")
        if job.status == "interrupted" and job.options.get("continuous"):
            raise ValueError("中断的泛化任务须先继续整个任务")
        revision = self._plan_revision(job)
        try:
            candidates = await plan_supplement(self, job, prompt)
        except Exception as exc:
            raise RuntimeError("用例补充规划失败，请检查 LLM 配置后重试") from exc
        if self.jobs.get(job_id) is not job or revision != self._plan_revision(job):
            raise ValueError("用例计划已更新，请重新生成候选用例")
        used = {c.name.casefold() for c in job.cases}
        for item in candidates:
            item["scenario"] = item.get("scenario") or "用例补充"
            item["display_name"] = self._unique_name(f"{item['scenario']} · {item['name']}", used)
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
                 "spec": c.rebuild_prompt or c.intent} for c in job.cases]
        messages = [
            {"role": "system", "content": (
                "评审 NPU 用例计划覆盖。以原始需求的明确条款和已选场景要求为检查范围，"
                "逐项核对算子或拓扑、参数枚举、输入形状、类型和输出。"
                "已覆盖项须指出用例名称；缺口须指出未覆盖的具体条款。未明确的要求归为信息不足，"
                "不能凭空要求额外精度阈值、NPU 布局、同步或工具参数。"
                "Data_Range 是本系统采样规则，与 NPU 原生参数无关。"
                "只评审计划，禁止据此推断执行结果。建议只列可实际补测的差异。"
                "直接返回以下四个字段，没有内容用空数组："
                '{"summary":"简短结论","covered":["覆盖项"],'
                '"gaps":["缺口"],"suggestions":["可补充的子任务"]}'
            )},
            {"role": "user", "content": json.dumps(
                {"requirement": job.prompt, "scenarios": job.options.get("scenarios", []),
                 "plan": plan}, ensure_ascii=False)},
        ]

        async def review():
            async with self.pools.llm:
                for attempt in range(2):
                    from ..harness.runtime import runtime
                    answer = await runtime(self, job).chat(messages, temperature=0.1, structured=True)
                    try:
                        result = extract_json(answer)
                        if not isinstance(result.get("summary"), str) or not result["summary"].strip():
                            raise ValueError("缺少非空的 summary")
                        for key in ("covered", "gaps", "suggestions"):
                            items = result.get(key)
                            if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
                                raise ValueError(f"{key} 必须是字符串数组")
                    except ValueError as exc:
                        if attempt:
                            raise RuntimeError(f"完备度报告格式不符合要求：{exc}") from exc
                        messages.append({"role": "user", "content": (
                            f"前次输出未通过格式校验：{exc}。按指定四字段重写完整 JSON，不添加其他文字。"
                        )})
                    else:
                        return {"case_ids": case_ids, **{key: result[key]
                                for key in ("summary", "covered", "gaps", "suggestions")}}

        report = await asyncio.wait_for(review(), timeout=120)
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
            "harness_spec": case.harness_spec, "harness_round": case.harness_round,
            "contract": case.contract,
        }, case_id=case.case_id)
        self.persist_case(case)

    # ---------- 落盘 ----------
    def job_dir(self, job_id: str) -> Path:
        return JOBS_DIR / job_id

    def case_dir(self, job: Job, case: Case, attempt: int | None = None) -> Path:
        number = case.attempt if attempt is None else attempt
        return self.job_dir(job.job_id) / "cases" / case.case_id / f"attempt_{number}"

    @staticmethod
    def _job_params(job: Job):
        return json.dumps({"options": job.options, "stats": job.stats,
                           "verdict": job.verdict, "coverage": job.coverage, "prompt": job.prompt,
                           "execution_error": job.execution_error,
                           "analysis_status": job.analysis_status, "analysis_error": job.analysis_error,
                           "harness_progress": job.harness_progress, "archive_cases": job.archive_cases,
                           "review_plan": job.review_plan},
                          ensure_ascii=False)

    def _persist_job(self, job: Job):
        if self.store._db is None:
            return
        row = (job.status, self._job_params(job), job.job_id)
        self._write_q_put("UPDATE jobs SET status=?, params=? WHERE job_id=?", row)

    def _write_q_put(self, sql: str, args: tuple):
        try:
            fut = asyncio.create_task(self._db_write(sql, args))
            self._db_writes.add(fut)
            def _cb(f):
                self._db_writes.discard(f)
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
            if cases is None and job.options.get("review_before_run") and not job.options.get("plan_approved"):
                await self._stage_plan(job, for_review=True)
                return
            if job.options.get("continuous"):
                from ..harness.continuous import run_continuous, run_continuous_case

                if cases is None:
                    await run_continuous(self, job)
                    if (job.options.get("do_analyze") and not job.token.cancelled
                            and job.cases and (job.options.get("mode") == "full_auto" or any(case.status == "failed" for case in job.cases))):
                        await self._stage_analyze(job)
                else:
                    await asyncio.gather(*(run_continuous_case(self, job, case) for case in cases))
                await self._finish(job)
                return
            if cases is None and "harness" in job.options:
                await self._run_harness(job)
            else:
                if cases is None:
                    if job.token.cancelled:
                        await self._finish(job)
                        return
                    if job.options.get("model_source"):
                        case = Case(case_id=f"{job.job_id}-c0", job_id=job.job_id, name=job.prompt,
                                    intent=job.prompt, scenario="原样模型", task="原样验证")
                        job.cases.append(case)
                        self._emit_case_created(case)
                        self.store.emit(job.job_id, "stage.completed", {
                            "stage": "plan", "summary": {"cases": 1, "source": "model"},
                        })
                    else:
                        await self._stage_plan(job)
                    cases = job.cases
                in_harness = "harness" in job.options
                execute = self._run_harness_case if in_harness else self._run_case
                await asyncio.gather(*(execute(job, case) for case in cases))
                if in_harness:
                    self._update_harness_progress(job, self._harness_candidates(job))
            if (job.options.get("do_analyze", True) and job.status == "running"
                    and not job.token.cancelled):
                await self._stage_analyze(job)
            await self._finish(job)
        except JobCancelled:
            await self._finish(job)
        except HarnessRoundTimedOut:
            self._interrupt(job)
        except asyncio.CancelledError:
            self._interrupt(job)
            raise
        except Exception as e:  # noqa: BLE001 — job 级兜底
            import traceback
            traceback.print_exc()
            self._fail_job(job, e)
        finally:
            self._tasks.pop(job.job_id, None)

    def _update_harness_progress(self, job: Job, candidates, **changes):
        from ..harness.spec import ConvCase, pairwise_coverage

        by_key = [(ConvCase(**case.harness_spec).key, case)
                  for case in job.cases if case.harness_spec is not None]
        planned = pairwise_coverage(candidates, {key for key, _ in by_key})
        admitted = {key for key, case in by_key
                    if case.stages.get("onnx_build", {}).get("status") == "passed"}
        coverage = pairwise_coverage(candidates, admitted)
        job.harness_progress.update(
            **coverage,
            planned_pairs=planned["covered_pairs"],
            planned_cases=len(by_key),
            admitted_cases=len(admitted),
            golden_passed=sum(c.stages.get("golden", {}).get("status") == "passed" for _, c in by_key),
            atc_passed=sum(c.stages.get("atc_compile", {}).get("status") == "passed" for _, c in by_key),
            precision_passed=sum(c.stages.get("compare", {}).get("status") == "passed" for _, c in by_key),
            **changes,
        )
        self.store.emit(job.job_id, "harness.progress", dict(job.harness_progress))
        self._persist_job(job)

    @staticmethod
    def _harness_candidates(job: Job):
        from ..harness.spec import ConvSweep, enumerate_cases

        sweep = ConvSweep.model_validate(job.options["harness"]["sweep"])
        return enumerate_cases(sweep, job.options["harness"].get("activation"))

    def _harness_diagnostics(self, job: Job, candidates):
        from ..harness.spec import ConvCase

        actionable = {"atc_conversion_error", "simulation_error", "precision_error"}

        def signature(stages):
            return next(((name, info["triage"]) for name, info in stages.items()
                         if info.get("status") == "failed" and info.get("triage") in actionable), None)

        # Only schedule differential points after an exact reproduction matches the failure.
        original = {case.case_id: case for case in job.cases if case.harness_spec}
        matches = []
        for replay in self.jobs.values():
            source = replay.options.get("model_source", {})
            if source.get("kind") != "reproduction" or source.get("job_id") != job.job_id:
                continue
            case = original.get(source.get("case_id"))
            if not case or replay.status != "completed" or not replay.cases or replay.cases[0].status != "failed":
                continue
            attempt = source.get("attempt")
            stages = case.stages if attempt == case.attempt else case.history.get(attempt, {}).get("stages", {})
            expected = signature(stages)
            if expected and signature(replay.cases[0].stages) == expected:
                matches.append(ConvCase(**case.harness_spec))
        return {candidate.key for candidate in candidates if any(
                    sum(left != right for left, right in zip(candidate.axes, reference.axes)) == 1
                    for reference in matches)}

    async def _run_harness(self, job: Job):
        from ..harness.spec import ConvCase, pick_batch

        config = job.options["harness"]
        candidates = self._harness_candidates(job)
        seen = {ConvCase(**case.harness_spec).key
                for case in job.cases if case.harness_spec is not None}
        active_round = max((case.harness_round or 0 for case in job.cases), default=0)

        # A stopped process can leave a completed pipeline without its evidence manifest.
        for case in job.cases:
            manifest = self.case_dir(job, case) / "harness-evidence.json"
            if case.status in {"passed", "failed"} and not manifest.is_file():
                await self._write_harness_evidence(job, case)

        unfinished = {"pending", "running", "interrupted"}
        pending = [case for case in job.cases if case.status in unfinished]
        completed_rounds = job.harness_progress.get("rounds_completed") or 0
        for case in pending:
            self._restart_case(job, case)
        if pending or active_round > completed_rounds:
            await self._finish_harness_round(job, candidates, active_round, pending)

        reason = "cancelled"
        while not job.token.cancelled:
            while job.status == "paused" and not job.token.cancelled and not job.harness_progress.get("stop_after_round"):
                await asyncio.sleep(.2)
            if job.token.cancelled:
                break
            if job.harness_progress.get("stop_after_round"):
                reason = "stop_after_round"
                break
            if disk_limit := config.get("max_disk_mb"):
                used = await asyncio.to_thread(self._disk_usage, self.job_dir(job.job_id))
                if used >= disk_limit * 1024**2:
                    reason = "disk_budget"
                    break
            if len(seen) >= config["max_cases"]:
                reason = "max_cases"
                break
            if config["max_rounds"] is not None and active_round >= config["max_rounds"]:
                reason = "max_rounds"
                break
            remaining = config["max_cases"] - len(seen)
            diagnostic = self._harness_diagnostics(job, candidates)
            specs = pick_batch(candidates, seen, min(remaining, config["cases_per_round"]),
                               diagnostic_keys=diagnostic)
            if not specs:
                reason = "space_exhausted"
                break

            active_round += 1
            cases = []
            seq = max((c.seq for c in job.cases), default=-1) + 1
            for offset, spec in enumerate(specs):
                label = spec.description
                case = Case(
                    case_id=f"{job.job_id}-c{seq + offset}", job_id=job.job_id,
                    name=label, intent=label, rebuild_prompt=label, seq=seq + offset,
                    task="已复现异常的单因素对照" if spec.key in diagnostic else "Conv 参数泛化",
                    scenario="异常对照" if spec.key in diagnostic else "Conv 泛化",
                    harness_spec={key: value for key, value in asdict(spec).items() if value is not None},
                    harness_round=active_round,
                )
                cases.append(case)
                seen.add(spec.key)
                job.cases.append(case)
                self._emit_case_created(case)

            if active_round == 1:
                self.store.emit(job.job_id, "stage.completed", {
                    "stage": "plan", "summary": {"cases": len(cases), "source": "harness"},
                })
            self.store.emit(job.job_id, "harness.round.started", {
                "round": active_round, "case_ids": [case.case_id for case in cases],
                "diagnostic_case_ids": [case.case_id for case in cases if case.scenario == "异常对照"],
            })
            self._update_harness_progress(job, candidates, active_round=active_round)
            await self._finish_harness_round(job, candidates, active_round, cases)

        job.harness_progress.pop("stop_after_round", None)
        self._update_harness_progress(job, candidates, active_round=None, stop_reason=reason)

    @staticmethod
    def _disk_usage(directory: Path) -> int:
        return sum(path.stat().st_size for path in directory.rglob("*")
                   if not path.is_symlink() and path.is_file())

    async def _finish_harness_round(self, job: Job, candidates, number: int, cases: list[Case]):
        work = asyncio.gather(*(self._run_harness_case(job, case) for case in cases))
        try:
            await asyncio.wait_for(work, timeout=job.options["harness"].get("round_timeout_s"))
        except asyncio.TimeoutError:
            self._update_harness_progress(job, candidates, active_round=number, stop_reason="round_timeout")
            raise HarnessRoundTimedOut() from None
        if not job.token.cancelled:
            self.store.emit(job.job_id, "harness.round.completed", {"round": number})
            self._update_harness_progress(job, candidates, active_round=None, rounds_completed=number)

    async def _run_harness_case(self, job: Job, case: Case):
        await self._run_case(job, case)
        if case.status in {"passed", "failed"}:
            await self._write_harness_evidence(job, case)

    async def _write_harness_evidence(self, job: Job, case: Case):
        from ..harness.campaign import record_evidence

        async def record():
            try:
                await asyncio.to_thread(record_evidence, self, job, case)
            except Exception as exc:
                self.store.emit(job.job_id, "stage.log", {
                    "line": f"泛化证据写入失败，保留执行产物：{str(exc)[:300]}",
                    "level": "warn",
                }, case_id=case.case_id, stage="harness")

        evidence = asyncio.create_task(record())
        try:
            await asyncio.shield(evidence)
        except asyncio.CancelledError:
            await evidence
            raise

    async def _stage_plan(self, job: Job, *, for_review=False):
        from ..stages.plan import run_plan
        self.store.emit(job.job_id, "stage.started", {"stage": "plan"})
        t0 = time.time()
        try:
            cases = await job.token.run(run_plan(self, job))
            used: set[str] = set()
            for c in cases:
                base = f"{c.scenario} · {c.name}" if c.scenario else c.name
                c.name = self._unique_name(base, used)
            if for_review:
                job.review_plan = [{key: getattr(case, key) for key in
                                    ("case_id", "name", "intent", "seq", "rebuild_prompt", "task", "scenario", "contract")}
                                   for case in cases]
                job.status = "review"
            else:
                job.cases = cases
                for case in cases:
                    self._emit_case_created(case)
            self.store.emit(job.job_id, "stage.completed",
                            {"stage": "plan", "summary": {"cases": len(cases)},
                             "elapsed_s": round(time.time() - t0, 1)})
            self._persist_job(job)
            if for_review:
                self.store.emit(job.job_id, "job.status", {"status": "review"})
        except (JobCancelled, asyncio.CancelledError) as exc:
            self._emit_stopped_stage(job, "plan", "cancelled" if isinstance(exc, JobCancelled) else "interrupted")
            raise
        except Exception as e:
            self.store.emit(job.job_id, "stage.failed",
                            {"stage": "plan", "error": str(e)[:500]}, stage="plan")
            raise

    def start_analysis(self, job_id: str):
        job = self.jobs[job_id]
        if job.status in ("running", "paused") or job_id in self._analysis_tasks:
            raise ValueError("任务正在执行或分析，请等待结束")
        if not any(case.stages and case.status in ("passed", "failed", "cancelled", "interrupted")
                   for case in job.cases):
            raise ValueError("当前没有可供归因的用例执行结果")

        async def analyze():
            try:
                await self._stage_analyze(job, token=CancelToken())
            finally:
                self._analysis_tasks.pop(job_id, None)

        job.analysis_status = "running"
        job.analysis_error = ""
        self._analysis_tasks[job_id] = asyncio.create_task(analyze())

    async def analyze_case_attempt(self, job: Job, case: Case):
        from ..stages.case_analysis import analyze_case

        if job.status in ("running", "paused") or job.job_id in self._analysis_tasks:
            raise ValueError("任务执行或分析结束后可手动分析本次尝试")

        async def analyze():
            try:
                return await analyze_case(self, job, case)
            finally:
                self._analysis_tasks.pop(job.job_id, None)

        task = asyncio.create_task(analyze())
        self._analysis_tasks[job.job_id] = task
        return await asyncio.shield(task)

    async def _stage_analyze(self, job: Job, *, token: CancelToken | None = None,
                             cases: list[Case] | None = None, round_number: int | None = None):
        from ..stages.analyze import run_analyze
        job.analysis_status = "running"
        job.analysis_error = ""
        self.store.emit(job.job_id, "stage.started", {"stage": "analyze"})
        self._persist_job(job)
        t0 = time.time()

        async def review():
            async with self.pools.llm:
                return await run_analyze(self, job, cases=cases, round_number=round_number)

        try:
            verdict = await (token or job.token).run(asyncio.wait_for(review(), timeout=120))
            job.verdict = verdict
            job.analysis_status = "passed"
            self.store.emit(job.job_id, "job.analyze.completed", verdict)
            self.store.emit(job.job_id, "stage.completed",
                            {"stage": "analyze", "summary": {"category": verdict.get("category")},
                             "elapsed_s": round(time.time() - t0, 1)})
        except (JobCancelled, asyncio.CancelledError) as exc:
            job.analysis_status = "cancelled" if isinstance(exc, JobCancelled) else "interrupted"
            self._emit_stopped_stage(job, "analyze", job.analysis_status)
            raise
        except Exception as exc:
            job.analysis_status = "failed"
            job.analysis_error = "AI 归因在 120 秒内未完成" if isinstance(exc, asyncio.TimeoutError) else str(exc)[:500]
            self.store.emit(job.job_id, "stage.failed",
                            {"stage": "analyze", "error": job.analysis_error}, stage="analyze")
        finally:
            self._persist_job(job)

    def _enabled_stages(self, job: Job) -> list[dict]:
        imported = job.options.get("model_source")
        return [s for s in CASE_STAGES
                if (not imported or s["name"] not in ("generate", "ir_check"))
                and job.options.get(STAGE_OPT[s["name"]], True)
                and (s["name"] != "compare" or job.options.get("do_golden", True))]

    async def _run_case(self, job: Job, case: Case):
        stages = self._enabled_stages(job)
        if case.harness_spec is not None or case.archive_seed is not None:
            stages = [{**stage, "pool": None} if stage["name"] == "generate" else stage
                      for stage in stages]
        case.status = "running"
        self.persist_case(case)
        budget = 0 if case.harness_spec is not None or case.archive_seed is not None else job.options.get("retry_budget", 3)
        while True:
            failed_stage = await self._run_chain(job, case, stages)
            if failed_stage is None:
                case.status = "passed"
                break
            stage_def, err = failed_stage
            if job.token.cancelled or err == "cancelled":
                case.status = "cancelled"
                break
            stage_info = case.stages.get(stage_def["name"], {})
            if (stage_def["triage"] != "generator_fault" or case.retry_used >= budget
                    or not stage_info.get("retryable", True)):
                case.status = "failed"
                break
            # 自动修复：把阶段错误反馈给生成器，产物不覆盖（attempt 目录隔离）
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
        self._complete_case(job, case)
        await self._analyze_completed_case(job, case)

    async def _analyze_completed_case(self, job: Job, case: Case):
        if self.llm is not None and job.options.get("do_analyze", True) and case.status in ("passed", "failed"):
            from ..stages.case_analysis import analyze_case

            try:
                await job.token.run(analyze_case(self, job, case))
            except JobCancelled:
                pass
            except OSError as exc:
                self.store.emit(job.job_id, "stage.log",
                                {"line": f"单用例分析产物读写失败：{exc}", "level": "warn"},
                                case_id=case.case_id, stage="analyze")

    def _complete_case(self, job: Job, case: Case):
        self.store.emit(job.job_id, "case.completed",
                        {"status": case.status, "attempt": case.attempt,
                         "retry_used": case.retry_used}, case_id=case.case_id)
        self.persist_case(case)

    def _emit_stopped_stage(self, job: Job, stage: str, status: str, case: Case | None = None):
        error = "用户取消" if status == "cancelled" else "服务停止，执行中断"
        if case is not None:
            case.stages[stage] = {"status": status, "attempt": case.attempt, "error": error}
        self.store.emit(job.job_id, "stage.failed",
                        {"stage": stage, "error": error, "triage": status},
                        case_id=case.case_id if case else None, stage=stage)

    async def _run_chain(self, job: Job, case: Case, stages: list[dict]) -> tuple[dict, str] | None:
        for stage in stages:
            name = stage["name"]
            impl = self._stage_impls.get(name)
            if impl is None:
                raise RuntimeError(f"未注册流水线阶段：{name}")

            async def execute():
                if job.token.cancelled:
                    raise JobCancelled()
                case.stages[name] = {"status": "running", "attempt": case.attempt}
                self.store.emit(job.job_id, "stage.started", {"stage": name, "attempt": case.attempt},
                                case_id=case.case_id, stage=name)
                return await asyncio.wait_for(impl(self, job, case), timeout=stage["timeout_s"])

            async def acquire_and_execute():
                while True:
                    while job.status == "paused":
                        await asyncio.sleep(.2)
                    if not stage["pool"]:
                        return await execute()
                    async with getattr(self.pools, stage["pool"]):
                        if job.status != "paused":
                            return await execute()

            if job.token.cancelled:
                return stage, "cancelled"
            t0 = time.time()
            try:
                result = await job.token.run(acquire_and_execute())
            except JobCancelled:
                if case.stages.get(name, {}).get("status") == "running":
                    self._emit_stopped_stage(job, name, "cancelled", case)
                return stage, "cancelled"
            except asyncio.CancelledError:
                if case.stages.get(name, {}).get("status") == "running":
                    self._emit_stopped_stage(job, name, "interrupted", case)
                raise
            except Exception as exc:
                error = f"阶段超时（{stage['timeout_s']}s）" if isinstance(exc, asyncio.TimeoutError) else str(exc)
                tool_status = getattr(exc, "status", "")
                triage = {"environment_error": "environment_error", "adapter_error": "tool_fault",
                          "tool_failed": "tool_fault", "timeout": "tool_fault",
                          "simulation_failed": "simulation_error"}.get(tool_status, stage["triage"])
                if not getattr(exc, "retryable", True):
                    triage = "environment_error"
                elif triage == "suspected_defect":
                    triage = {"atc_compile": "atc_conversion_error", "funcsim": "simulation_error",
                              "compare": "precision_error"}.get(name, triage)
                elapsed = round(time.time() - t0, 1)
                case.stages[name] = {"status": "failed", "error": error, "attempt": case.attempt,
                                     "elapsed_s": elapsed, "triage": triage, "retryable": triage == "generator_fault"}
                summary = getattr(exc, "stage_summary", None)
                if summary:
                    case.stages[name]["summary"] = summary
                if name == "compare" and case.compare_result:
                    summary = {k: v for k, v in case.compare_result.items() if k != "tensors"}
                    case.stages[name]["summary"] = summary
                self.store.emit(job.job_id, "stage.failed",
                                {"stage": name, "error": error, "triage": triage,
                                 "elapsed_s": elapsed, "summary": summary},
                                case_id=case.case_id, stage=name)
                return stage, error
            elapsed = round(time.time() - t0, 1)
            case.stages[name] = {"status": "passed", "summary": result or {}, "attempt": case.attempt,
                                 "elapsed_s": elapsed}
            self.store.emit(job.job_id, "stage.completed",
                            {"stage": name, "summary": result or {}, "elapsed_s": elapsed},
                            case_id=case.case_id, stage=name)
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
            self._complete_case(job, case)
            await self._analyze_completed_case(job, case)
            if job.options.get("do_analyze", True) and not job.token.cancelled:
                await self._stage_analyze(job)
            await self._finish(job)
        except JobCancelled:
            await self._finish(job)
        except asyncio.CancelledError:
            self._interrupt(job)
            raise
        except Exception as e:
            self._fail_job(job, e)
        finally:
            self._tasks.pop(job.job_id, None)

    def _fail_job(self, job: Job, error: Exception):
        job.status = "failed"
        job.execution_error = str(error)[:500] or "执行异常"
        self.store.emit(job.job_id, "job.failed", {"error": job.execution_error})
        self._persist_job(job)

    def _interrupt(self, job: Job):
        for case in job.cases:
            if case.status in ("running", "pending"):
                case.status = "interrupted"
                self._complete_case(job, case)
        job.status = "interrupted"
        self.store.emit(job.job_id, "job.interrupted", {})
        self._persist_job(job)

    async def _finish(self, job: Job):
        if job.options.get("continuous") and job.token.cancelled:
            job.harness_progress.pop("stop_after_round", None)
            job.harness_progress.update(active_round=None, waiting_reason=None, stop_reason="cancelled")
            self.store.emit(job.job_id, "harness.progress", dict(job.harness_progress))
        counts = {status: sum(c.status == status for c in job.cases)
                  for status in ("passed", "failed", "cancelled", "interrupted")}
        job.stats = {
            "total": len(job.cases), **counts,
            "duration_s": round(time.time() - job.created_ts, 1),
            "verdict": job.verdict.get("category", ""),
        }
        job.status = "cancelled" if job.token.cancelled else "completed"
        self.store.emit(job.job_id, "job.completed", {**job.stats, "status": job.status})
        self._persist_job(job)
        self._tasks.pop(job.job_id, None)

    # ---------- 查询 ----------
    @staticmethod
    def _evidence_summary(job):
        if job.status == "failed" and not job.cases:
            return "执行前失败"
        if job.status != "completed" or not job.cases:
            return ""
        failed = [c for c in job.cases if c.status == "failed"]
        if failed:
            groups = {"模型生成" if stage in ("generate", "ir_check", "onnx_build")
                      else {"golden": "参考推理", "atc_compile": "转换", "funcsim": "仿真",
                            "compare": "精度"}.get(stage, "执行")
                      for c in failed for stage, info in c.stages.items() if info.get("status") == "failed"}
            return (next(iter(groups)) if len(groups) == 1 else "执行") + "异常"
        if all(c.stages.get("compare", {}).get("status") == "passed" for c in job.cases):
            return "比对通过"
        return "未完成比对"

    async def list_jobs(self, status: str | None = None, q: str | None = None):
        out = []
        for job in sorted(self.jobs.values(), key=lambda j: -j.created_ts):
            if status and job.status != status:
                continue
            if q and q.lower() not in job.prompt.lower() and q.lower() not in job.job_id.lower():
                continue
            total = len(job.review_plan) if job.status == "review" else len(job.cases)
            passed = sum(1 for c in job.cases if c.status == "passed")
            out.append({
                "job_id": job.job_id, "prompt": job.prompt[:120],
                "status": job.status, "created_ts": job.created_ts,
                "soc": job.options.get("soc") if job.options.get("do_atc") else None,
                "total_cases": total, "passed_cases": passed,
                "failed_cases": sum(c.status == "failed" for c in job.cases),
                "active_round": job.harness_progress.get("active_round"),
                "evidence_summary": self._evidence_summary(job),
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
            "execution_error": job.execution_error,
            "last_event_id": self.store.last_id,
            "analysis_status": job.analysis_status, "analysis_error": job.analysis_error,
            "harness_progress": job.harness_progress,
            "cases": [{
                "case_id": c.case_id, "name": c.name, "intent": c.intent,
                "seq": c.seq, "status": c.status, "attempt": c.attempt,
                "task": c.task, "scenario": c.scenario, "history": c.history,
                "harness_spec": c.harness_spec, "harness_round": c.harness_round,
                "contract": c.contract,
                "archive_execution": c.archive_execution,
                "archive_failure_files": c.archive_failure_files,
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
            job.execution_error = params_d.get("execution_error", "")
            job.coverage = params_d.get("coverage", {})
            job.harness_progress = params_d.get("harness_progress", {})
            job.analysis_status = params_d.get("analysis_status", "passed" if job.verdict else "pending")
            job.analysis_error = params_d.get("analysis_error", "")
            if job.analysis_status == "running":
                job.analysis_status = "interrupted"
                job.analysis_error = "服务重启，AI 归因中断"
            # 事件回放补 case 级状态
            evs = await self.store.query_events(
                "SELECT id, ts, job_id, case_id, stage, type, payload FROM events"
                " WHERE job_id=? ORDER BY id ASC", (job_id,))
            if status == "failed" and not job.execution_error:
                job.execution_error = next((str(ev.payload.get("error", ""))[:500]
                                            for ev in reversed(evs) if ev.type == "job.failed"), "")
            job.archive_cases = params_d.get("archive_cases", [])
            job.review_plan = params_d.get("review_plan", [])
            case_map = {item["case_id"]: Case(job_id=job_id, **item) for item in job.archive_cases}
            if job.options.get("plan_approved"):
                case_map.update({item["case_id"]: Case(job_id=job_id, **item) for item in job.review_plan})
            order = list(case_map)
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
                             harness_spec=p.get("harness_spec"), harness_round=p.get("harness_round"),
                             contract=p.get("contract"),
                             rebuild_prompt=p.get("rebuild_prompt")
                             or saved_rp.get(cid, ""))
                    if cid not in case_map:
                        order.append(cid)
                    case_map[cid] = c
                elif ev.type == "harness.progress":
                    job.harness_progress = dict(p)
                elif ev.type == "harness.round.completed":
                    job.harness_progress.update(active_round=None, rounds_completed=p["round"])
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
                    if p.get("clear_coverage"):
                        c.archive_seed = None
                        c.contract = None
                        c.archive_execution = None
                    c.retry_used = p.get("retry_used", c.retry_used)
                    for stage in p["stages"]:
                        c.stages.pop(stage, None)
                elif ev.type == "stage.completed" and ev.case_id in case_map:
                    case_map[ev.case_id].stages[ev.stage or p.get("stage")] = {
                        "status": "passed", "summary": p.get("summary", {}),
                        "elapsed_s": p.get("elapsed_s")}
                elif ev.type == "stage.failed" and ev.case_id in case_map:
                    case_map[ev.case_id].stages[ev.stage or p.get("stage")] = {
                        "status": p["triage"] if p.get("triage") in ("cancelled", "interrupted") else "failed",
                        "error": p.get("error", ""), "elapsed_s": p.get("elapsed_s"),
                        "triage": p.get("triage"), "summary": p.get("summary")}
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
            if status in ("running", "paused"):
                terminal = next((e for e in reversed(evs) if e.type in
                                 ("job.completed", "job.failed", "job.interrupted",
                                  "job.submitted", "job.status")), None)
                if terminal and terminal.type == "job.completed":
                    job.status = terminal.payload.get("status", "completed")
                    job.stats = {k: v for k, v in terminal.payload.items() if k != "status"}
                    self._persist_job(job)
                    self.jobs[job_id] = job
                    continue
                self.store.emit(job_id, "job.interrupted", {})
                self._write_q_put(
                    "UPDATE jobs SET status='interrupted' WHERE job_id=?", (job_id,))
                self._write_q_put(
                    "UPDATE cases SET status='interrupted' WHERE job_id=? AND status='running'",
                    (job_id,))
            self.jobs[job_id] = job

    async def shutdown(self):
        tasks = [*self._tasks.values(), *self._analysis_tasks.values()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        for job in self.jobs.values():
            if job.status in ("running", "paused"):
                self._interrupt(job)
        if self._db_writes:
            await asyncio.gather(*self._db_writes, return_exceptions=True)


STAGE_OPT = {"generate": "do_convert", "ir_check": "do_convert",
             "onnx_build": "do_convert", "golden": "do_golden",
             "atc_compile": "do_atc", "funcsim": "do_funcsim",
             "compare": "do_funcsim"}  # stage 名 → options 开关键
