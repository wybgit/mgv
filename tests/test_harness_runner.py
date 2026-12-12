"""Regression checks for deterministic, resumable harness campaigns."""
import asyncio
import json

import pytest

from app import config
from app.core import runner
from app.core.events import EventStore
from app.harness.campaign import CampaignConfig
from app.harness.spec import ConvSweep
from app.stages.generate import run_generate


class UnusedLLM:
    async def chat(self, *_args, **_kwargs):
        pytest.fail("A structured Conv campaign called the LLM")


@pytest.fixture
async def campaign_manager(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "JOBS_DIR", tmp_path / "jobs")
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    store = EventStore(tmp_path / "harness.db")
    await store.open()
    manager = runner.JobManager(store, UnusedLLM(), None)
    try:
        yield manager, store
    finally:
        await manager.shutdown()
        await store.close()


def campaign(retention="all", max_rounds=None, max_cases=10):
    sweep = ConvSweep(
        resolutions=[(8, 8), (12, 12), (16, 16)],
        input_channels=[2], output_channels=[2], kernel_sizes=[3],
        strides=[1], dilations=[1], groups=[1], paddings=["same"],
    )
    return CampaignConfig(
        sweep=sweep, cases_per_round=2, max_rounds=max_rounds,
        max_cases=max_cases, retention=retention,
    ).model_dump(mode="json")


def options():
    return {
        "do_convert": True, "do_golden": True, "do_atc": False,
        "do_funcsim": False, "do_analyze": False,
        "soc": "Hi3519DV500", "docker_image": "mgv/fixture:test",
    }


async def submit(manager, **kwargs):
    return await manager.submit_harness("验证 FP32 Conv", campaign(**kwargs), options())


@pytest.mark.asyncio
async def test_campaign_tracks_rounds_retains_evidence_and_reproduces(campaign_manager):
    manager, store = campaign_manager
    job_id = await submit(manager, retention="failures")
    await asyncio.wait_for(manager._tasks[job_id], 30)

    snapshot = await manager.job_snapshot(job_id)
    progress = snapshot["harness_progress"]
    assert snapshot["status"] == "completed"
    assert snapshot["options"]["soc"] == "Hi3519DV500"
    assert snapshot["options"]["docker_image"] == "mgv/fixture:test"
    assert progress["stop_reason"] == "space_exhausted"
    assert progress["rounds_completed"] == 2
    assert progress["planned_cases"] == progress["admitted_cases"] == progress["golden_passed"] == 3
    assert progress["planned_pairs"] == progress["covered_pairs"] == progress["total_pairs"]
    assert progress["atc_passed"] == progress["precision_passed"] == 0
    assert len({case["name"] for case in snapshot["cases"]}) == 3

    job = manager.jobs[job_id]
    case = job.cases[0]
    attempt = manager.case_dir(job, case)
    manifest = json.loads((attempt / "harness-evidence.json").read_text())
    assert manifest["model_sha256"] and manifest["inputs_sha256"]
    assert manifest["retention"] == {"policy": "all", "planned_cleanup": []}
    assert (attempt / "onnx_build" / "model.onnx").is_file()
    assert not (await manager.rerun_case(job_id, case.case_id, prompt="改规格"))[0]

    assert (await manager.rerun_case(job_id, case.case_id))[0]
    await asyncio.wait_for(manager._tasks[job_id], 30)
    assert case.attempt == 1
    reproduction = json.loads((manager.case_dir(job, case) / "harness-evidence.json").read_text())
    assert reproduction["model_sha256"] == manifest["model_sha256"]
    assert reproduction["inputs_sha256"] == manifest["inputs_sha256"]

    await store._write_q.join()
    events = await store.replay(job_id=job_id)
    assert [ev.payload["round"] for ev in events if ev.type == "harness.round.completed"] == [1, 2]


@pytest.mark.asyncio
async def test_resume_only_restarts_unfinished_attempts(campaign_manager):
    manager, store = campaign_manager
    inside_case = asyncio.Event()

    async def block_second_case(mgr, job, case):
        if case.seq == 1:
            inside_case.set()
            await asyncio.Event().wait()
        return await run_generate(mgr, job, case)

    manager.register_stage("generate", block_second_case)
    job_id = await submit(manager)
    await asyncio.wait_for(inside_case.wait(), 3)
    job = manager.jobs[job_id]
    first, second = job.cases
    async def wait_for_first_case():
        while first.status == "running":
            await asyncio.sleep(.01)

    await asyncio.wait_for(wait_for_first_case(), 30)
    assert first.status == "passed"
    await manager.shutdown()
    await store._write_q.join()

    restored = runner.JobManager(store, UnusedLLM(), None)
    await restored.recover_on_startup()
    try:
        snapshot = await restored.job_snapshot(job_id)
        assert snapshot["status"] == "interrupted"
        assert [item["status"] for item in snapshot["cases"]] == ["passed", "interrupted"]
        assert (await restored.resume_harness(job_id))[0]
        await asyncio.wait_for(restored._tasks[job_id], 30)
        snapshot = await restored.job_snapshot(job_id)
        assert snapshot["status"] == "completed"
        assert [item["attempt"] for item in snapshot["cases"]] == [0, 1, 0]
        assert [item["harness_round"] for item in snapshot["cases"]] == [1, 1, 2]
        assert all(item["status"] == "passed" for item in snapshot["cases"])
        assert [item["case_id"] for item in snapshot["cases"][:2]] == [first.case_id, second.case_id]
    finally:
        await restored.shutdown()


@pytest.mark.asyncio
async def test_onnx_conformance_failure_blocks_golden_and_retains_artifacts(campaign_manager, monkeypatch):
    manager, _ = campaign_manager

    def reject(spec, path):
        assert path.is_file()
        raise ValueError(f"fixture invalid ONNX {spec.key}")

    monkeypatch.setattr("app.harness.spec.validate_onnx", reject)
    job_id = await submit(manager, retention="failures", max_cases=1)
    await asyncio.wait_for(manager._tasks[job_id], 30)

    snapshot = await manager.job_snapshot(job_id)
    progress = snapshot["harness_progress"]
    assert progress["stop_reason"] == "max_cases"
    assert progress["admitted_cases"] == progress["covered_pairs"] == 0
    assert progress["planned_cases"] == 1
    case = snapshot["cases"][0]
    assert case["status"] == "failed"
    assert case["retry_used"] == 0
    assert case["stages"]["onnx_build"]["status"] == "failed"
    assert "fixture invalid ONNX" in case["stages"]["onnx_build"]["error"]
    assert "golden" not in case["stages"]
    job = manager.jobs[job_id]
    attempt = manager.case_dir(job, job.cases[0])
    assert (attempt / "onnx_build" / "model.onnx").is_file()
    assert (attempt / "harness-evidence.json").is_file()


@pytest.mark.asyncio
async def test_graceful_stop_finishes_active_round(campaign_manager):
    manager, _ = campaign_manager
    entered = asyncio.Event()
    release = asyncio.Event()

    async def hold(mgr, job, case):
        entered.set()
        await release.wait()
        return await run_generate(mgr, job, case)

    manager.register_stage("generate", hold)
    job_id = await submit(manager)
    await asyncio.wait_for(entered.wait(), 3)
    manager.stop_after_harness_round(job_id)
    release.set()
    await asyncio.wait_for(manager._tasks[job_id], 30)
    snapshot = await manager.job_snapshot(job_id)
    assert snapshot["status"] == "completed"
    assert snapshot["harness_progress"]["stop_reason"] == "stop_after_round"
    assert [case["status"] for case in snapshot["cases"]] == ["passed", "passed"]


@pytest.mark.asyncio
async def test_continuous_expands_until_stopped_and_keeps_failed_attempt(campaign_manager, monkeypatch):
    from app.tools import mindcmd_adapter

    manager, _ = campaign_manager
    second = asyncio.Event()
    release = asyncio.Event()
    from tests.test_units import GOOD_IR

    class LLM:
        plans = 0

        async def chat(self, messages, **kwargs):
            role = messages[0]["content"]
            if "测试用例规划师" in role:
                self.plans += 1
                return '{"cases":[{"name":"case 1","intent":"point 1","rebuild_prompt":"point 1"}]}'
            if "已有用例设计增量用例" in role:
                self.plans += 1
                context = json.loads(messages[-1]["content"])
                assert len(context["recent_results"]) == self.plans - 1
                assert context["executed_coverage"]["passed_by_stage"]["compare"] == 1
                return json.dumps({"cases": [{"name": f"case {self.plans}",
                    "intent": f"point {self.plans}", "rebuild_prompt": f"point {self.plans}"}]})
            if "NPU 单用例结果分析师" in role:
                return json.dumps({"conclusion": "本次执行已核对", "next_check": ""})
            if "NPU 验证结果分析师" in role:
                failed = [line.split()[1] for line in messages[1]["content"].splitlines()
                          if line.startswith("## ") and "(status=failed," in line]
                return json.dumps({"category": "tool_suspected_defect", "conclusion": "待复现",
                                   "advice": "使用保留产物复跑", "findings": [{
                                       "case_ids": failed, "stage": "atc_compile", "cause": "转换失败",
                                       "confidence": "suspected", "evidence_ids": [], "next_check": "原样复跑",
                                   }]})
            return json.dumps(GOOD_IR)

    async def resolve(image):
        return "sha256:" + "1" * 64

    async def atc(mgr, job, case):
        folder = mgr.case_dir(job, case) / "npu"
        folder.mkdir()
        (folder / "oneclick.log").write_text("ATC log")
        if case.harness_round == 2:
            second.set()
            await release.wait()
            raise mindcmd_adapter.ToolError("conversion_rejected", "ATC rejected fixture")
        return {}

    async def passed(mgr, job, case):
        return {}

    monkeypatch.setattr(mindcmd_adapter, "resolve_image", resolve)
    manager.llm = LLM()
    manager.register_stage("atc_compile", atc)
    manager.register_stage("funcsim", passed)
    manager.register_stage("compare", passed)
    job_id = await manager.submit("持续验证", {"continuous": True})
    await asyncio.wait_for(second.wait(), 10)
    manager.stop_after_harness_round(job_id)
    release.set()
    await asyncio.wait_for(manager._tasks[job_id], 30)
    job = manager.jobs[job_id]
    assert job.status == "completed" and manager.llm.plans == 2
    assert job.harness_progress["stop_reason"] == "stop_after_round"
    success, failure = job.cases
    assert [success.status, failure.status] == ["passed", "failed"]
    coverage = job.harness_progress["executed_coverage"]
    assert coverage["unique_models"] == 1 and coverage["duplicates"] == 1
    assert coverage["passed_by_stage"]["onnx_build"] == 1
    assert coverage["recent_failures"][0]["case_id"] == failure.case_id
    directory = manager.case_dir(job, success)
    assert {str(file.relative_to(directory)) for file in directory.rglob("*") if file.is_file()} >= {
        "generate/ir.json", "continuous-evidence.json", "onnx_build/model.onnx",
        "onnx_build/input/X.bin", "npu/oneclick.log",
    }
    assert json.loads((directory / "continuous-evidence.json").read_text())["retention"] == "all"
    from app.stages.case_analysis import case_analysis_path
    assert all(json.loads(case_analysis_path(manager, job, case).read_text())["conclusion"] for case in job.cases)
    directory = manager.case_dir(job, failure)
    assert (directory / "onnx_build" / "model.onnx").is_file()
    assert (directory / "npu" / "oneclick.log").is_file()
    assert json.loads((directory / "continuous-evidence.json").read_text())["suspected_tool_failure"]
    assert (manager.job_dir(job_id) / "analysis" / "round_2" / "verdict.json").is_file()
    assert job.verdict["scope"]["total"] == 2 and job.verdict["scope"]["reviewed_failed"] == 1
    assert (await manager.delete(job_id))[0]
    assert not manager.job_dir(job_id).exists()
    assert await manager.store.replay(job_id=job_id) == []


@pytest.mark.asyncio
async def test_continuous_stops_while_waiting_for_planning(campaign_manager, monkeypatch):
    from app.harness import continuous
    from app.tools import mindcmd_adapter

    manager, _ = campaign_manager
    planning = asyncio.Event()
    cancelled = asyncio.Event()

    async def wait_for_llm(*_, **__):
        planning.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    async def resolve_image(_):
        return "sha256:" + "1" * 64

    monkeypatch.setattr(mindcmd_adapter, "resolve_image", resolve_image)
    monkeypatch.setattr(continuous, "run_plan", wait_for_llm)
    job_id = await manager.submit("轮次间停止", {"continuous": True})
    task = manager._tasks[job_id]
    await asyncio.wait_for(planning.wait(), 3)
    manager.stop_after_harness_round(job_id)
    await asyncio.wait_for(asyncio.shield(task), 3)
    assert cancelled.is_set()
    job = manager.jobs[job_id]
    assert job.status == "completed" and not job.cases
    assert job.harness_progress["stop_reason"] == "stop_after_round"


@pytest.mark.asyncio
async def test_interrupted_continuous_job_preserves_saved_round(campaign_manager):
    from app.core.runner import Case, Job

    manager, _ = campaign_manager
    job = Job("interrupted-continuous", "持续验证", status="interrupted", options={"continuous": True})
    case = Case("saved-case", job.job_id, "Conv", "验证 Conv", status="interrupted", harness_round=2)
    job.cases.append(case)
    manager.jobs[job.job_id] = job
    ok, detail = await manager.rerun_case(job.job_id, case.case_id)
    assert not ok and "须先继续整个任务" in detail
    with pytest.raises(ValueError, match="须先继续整个任务"):
        await manager.preview_supplement(job.job_id, "增加一个输入端点")
    with pytest.raises(ValueError, match="须先继续整个任务"):
        await manager.add_task(job.job_id, "补充", "增加一个输入端点")
    assert job.status == "interrupted" and case.harness_round == 2 and case.attempt == 0


@pytest.mark.asyncio
async def test_round_timeout_can_resume(campaign_manager):
    manager, _ = campaign_manager

    async def hold(*_):
        await asyncio.Event().wait()

    manager.register_stage("generate", hold)
    config = {**campaign(max_cases=1), "round_timeout_s": 0.1}
    job_id = await manager.submit_harness("超时恢复测试", config, options())
    await asyncio.wait_for(manager._tasks[job_id], 5)
    snapshot = await manager.job_snapshot(job_id)
    assert snapshot["status"] == "interrupted"
    assert snapshot["harness_progress"]["stop_reason"] == "round_timeout"
    assert snapshot["cases"][0]["status"] == "interrupted"
    manager.register_stage("generate", run_generate)
    manager.jobs[job_id].options["harness"]["round_timeout_s"] = 60
    assert (await manager.resume_harness(job_id))[0]
    await asyncio.wait_for(manager._tasks[job_id], 30)
    resumed = await manager.job_snapshot(job_id)
    assert resumed["cases"][0]["status"] == "passed" and resumed["cases"][0]["attempt"] == 1

def test_neighbour_selection_requires_matching_exact_replay():
    from dataclasses import asdict
    from app.harness.spec import ConvCase, enumerate_cases

    manager = runner.JobManager(None, UnusedLLM(), None)
    reference = ConvCase((8, 8), 2, 2, 3, 1, 1, 1, "same")
    failure = {"compare": {"status": "failed", "triage": "precision_error"}}
    original = runner.Job(job_id="original", prompt="", status="completed")
    original.cases.append(runner.Case(case_id="reference", job_id="original", name="", intent="",
                                      status="failed", harness_spec=asdict(reference), stages=failure))
    candidates = enumerate_cases(ConvSweep.model_validate(campaign()["sweep"]))
    assert manager._harness_diagnostics(original, candidates) == set()
    replica = runner.Job(job_id="replica", prompt="", status="completed", options={"model_source": {
        "kind": "reproduction", "job_id": "original", "case_id": "reference", "attempt": 0,
    }})
    replica.cases.append(runner.Case(case_id="replica-case", job_id="replica", name="", intent="",
                                     status="failed", stages=failure))
    manager.jobs[replica.job_id] = replica
    assert manager._harness_diagnostics(original, candidates) == {c.key for c in candidates if c != reference}
