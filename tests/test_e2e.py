"""Repeatable pipeline checks with deterministic LLM responses.

Set MGV_E2E_DOCKER=1 to run the real MindCmd cases as well.
"""
import asyncio
from copy import deepcopy
import json
import os

import httpx
import pytest

from app import config
from app.core import runner
from app.core.events import EventStore
from app.llm.client import LLMClient, LLMError
from app.tools.mindcmd_adapter import MindcmdTool
from tests.test_units import GOOD_IR


class FixtureLLM:
    def __init__(self, models):
        self.models = iter(models)
        self.generator_calls = 0

    async def chat(self, messages, on_delta=None, **_):
        if "测试用例规划师" in messages[0]["content"]:
            return json.dumps({"cases": [{"name": "fixture", "intent": "验证", "rebuild_prompt": "小模型"}]})
        self.generator_calls += 1
        value = next(self.models)
        if isinstance(value, Exception):
            raise value
        return json.dumps(value) if isinstance(value, dict) else value


@pytest.fixture
async def pipeline(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "JOBS_DIR", tmp_path / "jobs")
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    store = EventStore(tmp_path / "e2e.db")
    await store.open()
    manager = runner.JobManager(store, None, MindcmdTool())
    try:
        yield manager, store
    finally:
        await manager.shutdown()
        await store.close()


def options(docker=False, retry_budget=1):
    return {"do_convert": True, "do_golden": True, "do_atc": docker,
            "do_funcsim": docker, "do_analyze": False, "retry_budget": retry_budget}


@pytest.mark.asyncio
@pytest.mark.parametrize("outputs,expected,retries", [
    (['{"unfinished":', GOOD_IR], "passed", 1),
    (["", '{"unfinished":'], "failed", 1),
    ([LLMError("LLM HTTP 401", retryable=False)], "failed", 0),
])
async def test_generation_pipeline(pipeline, outputs, expected, retries):
    manager, store = pipeline
    manager.llm = FixtureLLM(outputs)
    job_id = await manager.submit("生成 Conv 验证模型", options())
    await asyncio.wait_for(manager._tasks[job_id], 30)
    snapshot = await manager.job_snapshot(job_id)
    case = snapshot["cases"][0]
    assert case["status"] == expected, case["stages"]
    assert case["retry_used"] == retries
    assert manager.llm.generator_calls == retries + 1
    if expected == "passed":
        assert case["stages"]["golden"]["summary"]["outputs"] == 1
    if retries:
        assert case["history"][0]["status"] == "failed"
    await store._write_q.join()
    events = await store.replay(job_id=job_id)
    assert sum(event.type == "case.retry" for event in events) == retries


@pytest.mark.asyncio
@pytest.mark.parametrize("when", ["planning", "queued", "running", "shutdown"])
async def test_cancel_or_interrupt_followed_by_recovery(pipeline, when):
    manager, store = pipeline
    entered = asyncio.Event()
    entered_plan = asyncio.Event()

    async def block(*_):
        entered.set()
        await asyncio.Event().wait()

    class LLM(FixtureLLM):
        async def chat(self, messages, on_delta=None, **_):
            entered_plan.set()
            if when == "planning":
                return await block()
            return await super().chat(messages, on_delta)

    manager.llm = LLM([GOOD_IR])
    manager.register_stage("generate", block)
    if when == "queued":
        manager.pools.llm = asyncio.Semaphore(0)

    job_id = await manager.submit("取消场景", options())
    task = manager._tasks[job_id]
    if when == "queued":
        # The planner uses the same pool. Let it finish, then occupy the slot
        # before the case starts.
        manager.pools.llm.release()
        await asyncio.wait_for(entered_plan.wait(), 3)
        await asyncio.wait_for(manager.pools.llm.acquire(), 3)
        for _ in range(100):
            if manager.jobs[job_id].cases and manager.jobs[job_id].cases[0].status == "running":
                break
            await asyncio.sleep(.01)
        assert not entered.is_set() and manager.jobs[job_id].cases[0].status == "running"
    else:
        await asyncio.wait_for(entered.wait(), 3)

    if when == "shutdown":
        await manager.shutdown()
        expected = "interrupted"
    else:
        await manager.cancel(job_id)
        await asyncio.wait_for(task, 3)
        expected = "cancelled"
    await manager.shutdown()
    await store._write_q.join()
    restored = runner.JobManager(store, None, None)
    await restored.recover_on_startup()
    snapshot = await restored.job_snapshot(job_id)
    assert snapshot["status"] == expected
    assert all(c["status"] == expected and c["retry_used"] == 0 for c in snapshot["cases"])
    assert not any(e.type in ("case.retry", "job.failed") for e in await store.replay(job_id=job_id))


@pytest.mark.asyncio
@pytest.mark.parametrize("reason,delta,match", [
    ("length", {"content": "{"}, "长度上限"),
    ("stop", {"reasoning_content": "think"}, "仅返回思考"),
])
async def test_incomplete_llm_stream(monkeypatch, reason, delta, match):
    from app.llm import client

    actual_factory = httpx.AsyncClient
    data = {"choices": [{"delta": delta, "finish_reason": reason}]}
    transport = httpx.MockTransport(lambda request: httpx.Response(
        200, text="data: " + json.dumps(data) + "\n\ndata: [DONE]\n\n"))
    monkeypatch.setattr(client, "load_api_key", lambda: "test")
    monkeypatch.setattr(client.httpx, "AsyncClient", lambda **kwargs: actual_factory(transport=transport, **kwargs))
    with pytest.raises(LLMError, match=match) as error:
        await LLMClient().chat([])
    assert error.value.partial == delta.get("content", "")



@pytest.mark.asyncio
async def test_structured_intern_request_uses_non_thinking_mode(monkeypatch):
    from app.llm import client

    sent = []
    actual_factory = httpx.AsyncClient

    def serve(request):
        sent.append(json.loads(request.content))
        data = {"choices": [{"delta": {"content": "{}"}, "finish_reason": "stop"}]}
        return httpx.Response(200, text="data: " + json.dumps(data) + "\n\ndata: [DONE]\n\n")

    host = {"base_url": "https://chat.intern-ai.org.cn/api/v1"}
    monkeypatch.setattr(client, "load_settings", lambda: {"llm": host})
    monkeypatch.setattr(client, "load_api_key", lambda: "test")
    monkeypatch.setattr(client.httpx, "AsyncClient", lambda **kw: actual_factory(transport=httpx.MockTransport(serve), **kw))
    await LLMClient().chat([], structured=True)
    await LLMClient().chat([])
    host["base_url"] = "https://provider.test/v1"
    await LLMClient().chat([], structured=True)
    assert sent[0]["thinking_mode"] is False
    assert "thinking_mode" not in sent[1] and "thinking_mode" not in sent[2]


@pytest.mark.asyncio
async def test_coverage_repairs_invalid_fields(pipeline):
    manager, store = pipeline
    job = runner.Job("review", "检查覆盖", status="completed")
    job.cases.append(runner.Case("case", job.job_id, "fixture", "覆盖卷积"))
    manager.jobs[job.job_id] = job
    manager.llm = FixtureLLM([
        '{"summary":"缺少字段","covered":"错误格式"}',
        '{"summary":"已分析","covered":["卷积"],"gaps":[],"suggestions":[]}',
    ])
    report = await manager.analyze_coverage(job.job_id)
    assert manager.llm.generator_calls == 2
    assert report == {"case_ids": ["case"], "summary": "已分析", "covered": ["卷积"],
                      "gaps": [], "suggestions": []}
    await store._write_q.join()
    assert any(event.type == "job.coverage" for event in await store.replay(job_id=job.job_id))



def test_generator_template_is_executable():
    from app.dsl.ir2onnx import build_onnx
    from app.dsl.schema import validate_ir
    from app.llm.jsonl import extract_json
    from app.llm.prompts import DSL_SPEC

    ir = extract_json(DSL_SPEC)
    validate_ir(ir)
    model, _ = build_onnx(ir)
    assert [value.name for value in model.graph.output] == ["Y"]


@pytest.mark.asyncio
async def test_manual_analysis_works_when_auto_analysis_disabled(pipeline):
    from fastapi import FastAPI
    from app.api.jobs import create_jobs_router

    manager, store = pipeline
    manager.llm = FixtureLLM([GOOD_IR, '{"category":"bad"}',
                              '{"category":"pass","conclusion":"参考推理通过","advice":""}'])
    job_id = await manager.submit("归因验证", options())
    await manager._tasks[job_id]
    assert manager.jobs[job_id].analysis_status == "pending"
    app = FastAPI()
    app.include_router(create_jobs_router(lambda: manager, lambda: store))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(f"/api/jobs/{job_id}/analysis")
        assert response.status_code == 202
    if job_id in manager._analysis_tasks:
        await manager._analysis_tasks[job_id]
    snapshot = await manager.job_snapshot(job_id)
    assert snapshot["status"] == "completed" and snapshot["analysis_status"] == "passed"
    assert snapshot["verdict"]["conclusion"] == "参考推理通过"
    assert (manager.job_dir(job_id) / "analysis" / "verdict.json").exists()


@pytest.mark.asyncio
async def test_supplement_uses_existing_scenario(pipeline):
    manager, _ = pipeline
    job = runner.Job("supplement", "卷积", status="completed", options={"scenarios": [
        {"name": "边界值", "prompts": ["输入通道取最小合法值"]},
    ]})
    manager.jobs[job.job_id] = job
    class Supplement:
        async def chat(self, messages, **kwargs):
            context = json.loads(messages[-1]["content"])
            assert context["prompt"] == "增加单输入通道"
            assert context["scenarios"][0]["prompts"] == ["输入通道取最小合法值"]
            return json.dumps({"cases": [
                {"name": "conv_c1", "scenario": "边界值", "rebuild_prompt": "单输入通道卷积"},
                {"name": "extra", "scenario": "虚构名称", "rebuild_prompt": "补充合法最小尺寸"},
            ]})
    manager.llm = Supplement()
    result = await manager.preview_supplement(job.job_id, "增加单输入通道")
    assert [item["display_name"] for item in result["candidates"]] == ["边界值 · conv_c1", "用例补充 · extra"]


def multi_output_ir():
    ir = deepcopy(GOOD_IR)
    first = ir["Nodes"][0]
    first["Outputs"][0]["Name"] = "Y0"
    second = deepcopy(first)
    second["Node_Name"] = "conv2"
    second["Inputs"][1]["Name"] = "W2"
    second["Inputs"][2]["Name"] = "B2"
    second["Outputs"][0]["Name"] = "Y1"
    ir["Nodes"].append(second)
    ir["Model_Outputs"] = ["Y0", "Y1"]
    return ir


def multi_input_ir():
    ir = deepcopy(GOOD_IR)
    tensor = {"Shape": "1,3,8,8", "Data_Type": "float32", "Data_Format": "Online"}
    inputs = [{**tensor, "Name": "Z", "Data_Range": [0.2, 0.5]},
              {**tensor, "Name": "A", "Data_Range": [0.6, 0.9]}]
    out = {"Name": "Y", "Shape": "1,3,8,8", "Data_Type": "float32"}
    ir.update(Model_Inputs=["Z", "A"], Model_Outputs=["Y"], Nodes=[{
        "Node_Name": "sub", "Op_Type": "Sub", "Inputs": inputs, "Outputs": [out], "Attributes": {},
    }])
    return ir


@pytest.mark.asyncio
@pytest.mark.skipif(os.environ.get("MGV_E2E_DOCKER") != "1", reason="opt-in real Docker run")
@pytest.mark.parametrize("name,model,expected", [
    ("单输入卷积", GOOD_IR, 1),
    ("双输入非交换运算", multi_input_ir(), 1),
    ("双输出并行卷积", multi_output_ir(), 2),
])
async def test_real_docker_pipeline(pipeline, name, model, expected):
    manager, _ = pipeline
    if image := os.environ.get("MGV_E2E_IMAGE"):
        config.save_settings({"npu": {"image": image}})
    manager.llm = FixtureLLM([model])
    job_id = await manager.submit(name, options(docker=True, retry_budget=0))
    await asyncio.wait_for(manager._tasks[job_id], 90)
    case = (await manager.job_snapshot(job_id))["cases"][0]
    assert case["status"] == "passed", case["stages"]
    assert case["stages"]["atc_compile"]["summary"]["image_id"].startswith("sha256:")
    metrics = case["stages"]["compare"]["summary"]
    assert metrics["outputs"] == metrics["expected_outputs"] == expected
    print(name, f"outputs={expected}", f"min_cosine={metrics['cosine']}")
