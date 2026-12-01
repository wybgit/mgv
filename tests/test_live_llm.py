"""Opt-in check of the configured LLM; results stay in a temporary job store."""
import asyncio
import os

import pytest

from app import config
from app.core import runner
from app.core.events import EventStore
from app.llm.client import LLMClient
from app.tools.mindcmd_adapter import MindcmdTool

pytestmark = pytest.mark.skipif(os.environ.get("MGV_E2E_LLM") != "1", reason="opt-in configured LLM")


@pytest.mark.asyncio
async def test_live_llm_generation_coverage_and_attribution(tmp_path, monkeypatch):
    assert config.load_api_key(), "Configure the LLM API key before running --live-llm"
    monkeypatch.setattr(runner, "JOBS_DIR", tmp_path / "jobs")
    docker = os.environ.get("MGV_E2E_DOCKER") == "1"
    if image := os.environ.get("MGV_E2E_IMAGE"):
        original_settings = runner.load_settings
        monkeypatch.setattr(runner, "load_settings", lambda: {
            **original_settings(), "npu": {**original_settings()["npu"], "image": image},
        })
    store = EventStore(tmp_path / "jobs.db")
    await store.open()
    manager = runner.JobManager(store, LLMClient(), MindcmdTool())
    try:
        job_id = await manager.submit(
            "只规划一个用例：FP32 ONNX opset 13，输入 X [1,3,8,8]，单个 Conv，"
            "权重 W [4,3,3,3]、stride 1、四边 pad 1、无偏置，输出 Y [1,4,8,8]。"
            "输入与权重用 Data_Range，不展开常量数组。",
            {"do_convert": True, "do_golden": True, "do_atc": docker, "do_funcsim": docker,
             "do_analyze": True, "retry_budget": 1})
        await asyncio.wait_for(manager._tasks[job_id], 300)
        snapshot = await manager.job_snapshot(job_id)
        assert len(snapshot["cases"]) == 1
        case = snapshot["cases"][0]
        assert case["status"] == "passed", case["stages"]
        assert case["stages"]["golden"]["summary"]["first_shape"] == [1, 4, 8, 8]
        if docker:
            assert case["stages"]["compare"]["summary"]["outputs"] == 1
        assert snapshot["analysis_status"] == "passed", snapshot["analysis_error"]
        report = await asyncio.wait_for(manager.analyze_coverage(job_id), 125)
        assert report["summary"].strip() and report["covered"]
        assert report["case_ids"] == [case["case_id"]]
    finally:
        await manager.shutdown()
        await store.close()
