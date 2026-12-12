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
from tests.network_scenarios import SCENARIOS, network_ir, network_prompt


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

@pytest.mark.parametrize(("review", "invalid_output", "complexity", "force"), [
    ("accept", False, "complex", False),
    ("revise", False, "complex", False),
    ("accept", True, "complex", False),
    ("accept", False, "simple", True),
    ("accept", False, "simple", False),
])
async def test_full_auto_agent_plan_publishes_evidence_and_respects_review(pipeline, review, invalid_output, complexity, force):
    from app.core.workbench import workbench_snapshot
    from app.harness.agents import discussion

    manager, store = pipeline
    contract = {
        "opset": 13,
        "inputs": [{"name": "X", "shape": [1, 3, 8, 8], "dtype": "FLOAT"}],
        "outputs": [{"name": "Y", "shape": [1, 4, 8, 8], "dtype": "FLOAT"}],
        "initializers": [{"name": "W", "shape": [4, 3, 3, 3], "dtype": "FLOAT"},
                         {"name": "B", "shape": [4], "dtype": "FLOAT"}],
        "nodes": [{"op": "Conv", "inputs": ["X", "W", "B"], "outputs": ["Y"], "attrs": {"pads": [1, 1, 1, 1]}}],
    }
    if invalid_output:
        contract["outputs"][0]["values"] = 0.25
    config.save_settings({"verify": {"force_discussion": force}})
    discusses = force or complexity == "complex"

    class AgentReplies:
        def __init__(self):
            replies = [
                {"complexity": complexity, "summary": "模型规格复杂度已判断"},
                {"summary": "Conv 基线", "cases": [{"name": "Conv", "intent": "验证 Conv", "contract": contract,
                                                     "rebuild_prompt": "生成固定尺寸 Conv"}]},
            ]
            if discusses:
                replies.extend([{"verdict": review, "summary": "审核结果"},
                                {"action": "accept", "summary": "执行建议"}])
            self.replies = iter([*replies, GOOD_IR])

        async def chat(self, *args, **kwargs):
            return json.dumps(next(self.replies))

    manager.llm = AgentReplies()
    job_id = await manager.submit("Conv", {**options(retry_budget=0), "mode": "full_auto",
                                           "max_discussion_rounds": 1, "review_before_run": True})
    config.save_settings({"verify": {"force_discussion": not force}})
    await asyncio.wait_for(manager._tasks[job_id], 30)
    job = manager.jobs[job_id]
    transcript = discussion(manager.job_dir(job_id))
    expected = ["intent", "discussion_started", "proposal", "review", "decision"] if discusses else [
        "intent", "proposal", "decision"]
    assert [item["phase"] for item in transcript] == expected
    assert {item["round"] for item in transcript} == ({0, 1} if discusses else {0})
    assert ("强制开启 A/B 讨论" in transcript[0]["text"]) is force
    assert job.options["force_discussion"] is force
    assert job.options["review_before_run"] is False
    assert all(event.payload.get("status") != "review" for event in await store.replay(job_id=job_id))
    if review == "revise" or invalid_output:
        assert job.status == "failed"
        assert not job.cases
        assert "无可执行计划" in job.execution_error
        if invalid_output:
            assert "输出元素值属于推理检查" in job.execution_error
    else:
        assert job.status == "completed"
        assert job.cases[0].status == "passed"
        view = workbench_snapshot(manager, job, job.cases[0].case_id, 0)
        paths = {item["path"] for item in view["files"]}
        assert "agent/plan-v1.json" in paths
        assert any(path.endswith("/model.onnx") for path in paths)
        planned = json.loads((manager.job_dir(job_id) / "agent" / "plan-v1.json").read_text("utf-8"))
        assert set(planned["cases"][0]["contract"]["outputs"][0]) == {"name", "shape", "dtype"}


@pytest.mark.asyncio
@pytest.mark.parametrize("topology", list(SCENARIOS))
async def test_cascaded_network_reference_pipeline(pipeline, topology):
    import onnx

    manager, _ = pipeline
    ir = network_ir(topology)
    manager.llm = FixtureLLM([ir])
    job_id = await manager.submit(network_prompt(topology), options(retry_budget=0))
    await asyncio.wait_for(manager._tasks[job_id], 45)
    job = manager.jobs[job_id]
    case, = job.cases
    assert case.status == "passed", case.stages
    assert all(case.stages[stage]["status"] == "passed" for stage in ("generate", "ir_check", "onnx_build", "golden"))
    graph = onnx.load(manager.case_dir(job, case) / "onnx_build" / "model.onnx").graph
    assert [node.op_type for node in graph.node] == [node["Op_Type"] for node in ir["Nodes"]]
    assert [tensor.name for tensor in graph.input] == ir["Model_Inputs"]
    stored_shapes = {
        tensor.name: [dim.dim_value for dim in tensor.type.tensor_type.shape.dim]
        for tensor in [*graph.value_info, *graph.output]
    }
    for node in ir["Nodes"]:
        for output in node["Outputs"]:
            assert stored_shapes[output["Name"]] == [int(dim) for dim in output["Shape"].split(",")]
    assert case.stages["golden"]["summary"]["first_shape"] == [
        int(dim) for dim in ir["Nodes"][-1]["Outputs"][0]["Shape"].split(",")]


@pytest.mark.asyncio
@pytest.mark.skipif(os.environ.get("MGV_E2E_CASCADE_DOCKER") != "1", reason="opt-in dual-platform cascade matrix")
@pytest.mark.parametrize("topology", list(SCENARIOS))
@pytest.mark.parametrize("target", ["Hi3519DV500", "Hi3516CV610"])
async def test_cascaded_network_real_docker(pipeline, tmp_path, topology, target):
    from app.dsl.ir2onnx import convert
    from app.dsl.schema import validate_ir
    from app.harness.seeds import copy_reproduction
    from app.tools.mindcmd_adapter import resolve_image

    manager, _ = pipeline
    model_dir = tmp_path / "source"
    model_dir.mkdir()
    convert(validate_ir(network_ir(topology)), model_dir, seed=29)
    prepared = tmp_path / "prepared"
    fingerprint = copy_reproduction(model_dir, prepared)
    profile_image = config.load_settings()["npu"]["profiles"][target]["image"]
    job_id = await manager.submit_prepared_model(
        network_prompt(topology),
        {**options(True, 0), "soc": target, "docker_image": profile_image,
         "docker_image_id": await resolve_image(profile_image), "strict_soc": True,
         "precision": {"default": {"cosine_min": 0.95}}},
        {"kind": "cascade-regression", **fingerprint}, prepared,
    )
    await asyncio.wait_for(manager._tasks[job_id], 120)
    job = manager.jobs[job_id]
    case, = job.cases
    assert case.stages["onnx_build"]["summary"]["model_sha256"] == fingerprint["model_sha256"]
    assert case.stages["atc_compile"]["summary"]["observed_soc"] == target
    assert case.stages["funcsim"]["status"] == "passed"
    comparison = case.stages["compare"].get("summary") or {}
    if (topology == "cnn" and target == "Hi3519DV500" and case.status == "failed"
            and comparison.get("cosine") == 0.0 and comparison.get("outputs") == 1):
        pytest.xfail("19DV500 的 CNN 分类链复现零余弦异常，见级联 E2E 验收记录")
    assert case.status == "passed", case.stages
    assert comparison["outputs"] == comparison["expected_outputs"] == 1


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
    class EvidenceLLM(FixtureLLM):
        async def chat(self, messages, **kwargs):
            if "NPU 验证结果分析师" in messages[0]["content"]:
                assert "npu/oneclick.log" in messages[1]["content"]
                assert "[exec_command] atc --soc_version=Hi3519DV500" in messages[1]["content"]
                assert "generate/ir.json" in messages[1]["content"]
                assert "同名张量 Y" in messages[1]["content"]
            return await super().chat(messages, **kwargs)

    manager.llm = EvidenceLLM([GOOD_IR, '{"category":"bad"}',
                               '{"category":"pass","conclusion":"参考推理通过","advice":""}'])
    job_id = await manager.submit("归因验证", options())
    await manager._tasks[job_id]
    assert manager.jobs[job_id].analysis_status == "pending"
    job = manager.jobs[job_id]
    attempt = manager.case_dir(job, job.cases[0])
    (attempt / "npu").mkdir()
    (attempt / "npu" / "oneclick.log").write_text(
        "\x1b[34m[exec_command] atc --soc_version=Hi3519DV500\x1b[0m\n" + "unrelated detail\n" * 1000
    )
    mindcmd_reference = attempt / "npu/workspace/model_test/output/project_test/dump/float/Y.0.123.npy"
    mindcmd_reference.parent.mkdir(parents=True)
    mindcmd_reference.write_bytes((attempt / "golden/Y.npy").read_bytes())
    job.cases[0].stages["compare"] = {"status": "failed", "summary": {"failed_outputs": ["Y"]}}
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
    evidence = json.loads((manager.job_dir(job_id) / snapshot["verdict"]["evidence_path"]).read_text())
    logs = next(item for item in evidence if item["path"].endswith("/npu/oneclick.log"))
    assert logs["attempt"] == 0 and logs["job_id"] == job_id
    assert "\x1b" not in logs["excerpt"] and len(logs["excerpt"]) <= 5850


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


@pytest.mark.asyncio
async def test_harness_api_runs_approved_conv_sweep(pipeline):
    from fastapi import FastAPI

    from app.api.harness import create_harness_router
    from app.api.jobs import create_jobs_router
    from app.harness.spec import ConvCase

    manager, store = pipeline
    scope = {
        "resolutions": [[8, 8], [16, 20]], "input_channels": [2], "output_channels": [2],
        "kernel_sizes": [1, 3], "strides": [1], "dilations": [1], "groups": [1], "paddings": ["same"],
    }

    class Planner:
        async def chat(self, messages, **options):
            assert messages[-1]["content"] == "验证 Conv"
            assert options["structured"]
            return json.dumps({"sweep": scope, "clarifications": []})

    manager.llm = Planner()
    app = FastAPI()
    app.include_router(create_harness_router(lambda: manager))
    app.include_router(create_jobs_router(lambda: manager, lambda: store))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        plan = await client.post("/api/harness/plan", json={"description": "验证 Conv"})
        assert plan.status_code == 200 and plan.json()["sweep"] == scope
        body = {"description": "验证 Conv", "campaign": {
            "sweep": scope, "max_rounds": None, "max_cases": 8, "cases_per_round": 2, "retention": "failures",
        }}
        assert (await client.post("/api/harness/run", json={**body, "options": {"do_atc": True}})).status_code == 422
        assert (await client.post("/api/harness/run", json={**body, "options": {"do_golden": False}})).status_code == 422
        response = await client.post("/api/harness/run", json=body)
        assert response.status_code == 202, response.text
        job_id = response.json()["job_id"]
        await asyncio.wait_for(manager._tasks[job_id], 30)
        snapshot = (await client.get(f"/api/jobs/{job_id}")).json()
        assert snapshot["status"] == "completed", snapshot
        assert snapshot["harness_progress"] == {
            "planned_cases": 4, "planned_pairs": 43, "covered_pairs": 43, "total_pairs": 43,
            "admitted_cases": 4, "golden_passed": 4, "atc_passed": 0, "precision_passed": 0,
            "active_round": None, "rounds_completed": 2, "stop_reason": "space_exhausted",
        }
        assert len({ConvCase(**c["harness_spec"]).key for c in snapshot["cases"]}) == 4
        assert [c["harness_round"] for c in snapshot["cases"]] == [1, 1, 2, 2]
        for case in manager.jobs[job_id].cases:
            assert case.status == "passed", case.stages
            attempt = manager.case_dir(manager.jobs[job_id], case)
            evidence = json.loads((attempt / "harness-evidence.json").read_text())
            assert evidence["round"] == case.harness_round
            assert len(evidence["model_sha256"]) == len(evidence["inputs_sha256"]["X.bin"]) == 64
            assert evidence["retention"] == {"policy": "all", "planned_cleanup": []}
            assert (attempt / "onnx_build" / "model.onnx").is_file()


@pytest.mark.asyncio
@pytest.mark.parametrize(("target", "image"), [
    ("Hi3516CV610", "mgv/qiankunbp-svp:5.0.3.17"),
    ("Hi3519DV500", "swr.cn-north-4.myhuaweicloud.com/hi_spark/qiankunbp:2.1.0-atc-mindcmd"),
])
@pytest.mark.skipif(os.environ.get("MGV_E2E_DOCKER") != "1", reason="requires the local CV610 and 19DV500 Docker images")
async def test_harness_compiles_and_compares_on_target(pipeline, target, image):
    manager, _ = pipeline
    config = {
        "sweep": {
            "resolutions": [[8, 12]], "input_channels": [3], "output_channels": [4],
            "kernel_sizes": [3], "strides": [1], "dilations": [1], "groups": [1], "paddings": ["same"],
        },
        "target": target, "activation": "Relu", "max_rounds": 1, "max_cases": 1,
        "cases_per_round": 1, "retention": "all",
    }
    opts = {**options(True, 0), "soc": target, "docker_image": image,
            "precision": {"version": 1, "default": {"cosine_min": 0.95},
                          "outputs": {"Y": {"atol": 0.1, "rtol": 0.1}}}}
    job_id = await manager.submit_harness(f"{target} Conv smoke", config, opts)
    await asyncio.wait_for(manager._tasks[job_id], 300)
    job = manager.jobs[job_id]
    case = job.cases[0]
    assert case.status == "passed", case.stages
    evidence = json.loads((manager.case_dir(job, case) / "harness-evidence.json").read_text())
    assert evidence["target_evidence"]["target_attestation"] == "match"
    assert evidence["target_evidence"]["observed_soc"] == target
    assert evidence["backend"]["image_id"].startswith("sha256:")
    assert job.harness_progress["precision_passed"] == 1
    compare = json.loads((manager.case_dir(job, case) / "compare" / "report.json").read_text())
    assert compare["precision_policy"]["version"] == 1
    assert compare["tensors"]["Y"]["values_over_tolerance"] == 0
    assert compare["simulator_shape_verified"]
    assert compare["tensors"]["Y"]["simulator_shape"] == [1, 4, 8, 12]


@pytest.mark.parametrize(("actual", "expected"), [
    ("Hi3516CV610", "match"), ("Hi3519DV500", "mismatch"), (None, "unknown"),
])
def test_atc_target_evidence_uses_executed_command(tmp_path, actual, expected):
    from app.harness.target import target_evidence

    log = tmp_path / "oneclick.log"
    lines = ["ATC banner example --soc_version=Hi3516CV610"]
    if actual:
        lines.append(f"[exec_command] /usr/local/Ascend/ascend-toolkit/6.10/bin/atc/bin/atc --soc_version='{actual}'")
    log.write_text("\n".join(lines))
    result = target_evidence(log, "Hi3516CV610")
    assert result["target_attestation"] == expected
    assert result["observed_soc"] == actual
    assert result["atc_toolkits"] == (["6.10"] if actual else [])


@pytest.mark.asyncio
async def test_named_output_precision_policy_and_mapping_evidence(pipeline):
    import numpy as np
    from app.stages.compare import run_compare

    manager, _ = pipeline
    job = runner.Job(job_id="precision", prompt="", options={
        "precision": {"default": {"cosine_min": 0.99, "atol": 0.1}, "outputs": {"B": {"atol": 0.01}}},
    })
    case = runner.Case(case_id="c0", job_id=job.job_id, name="two outputs", intent="")
    folder = manager.case_dir(job, case)
    (folder / "golden").mkdir(parents=True)
    for name in ("A", "B"):
        np.save(folder / "golden" / f"{name}.npy", np.array([[1.0, 2.0]], dtype=np.float32))
        np.array([1.02, 2.04], dtype=np.float32).tofile(folder / f"{name}.0.1.bin")
    case.npu_report = {"sim_dumps": [str(folder / f"{name}.0.1.bin") for name in ("B", "A")]}
    with pytest.raises(RuntimeError, match="B: elementwise_tolerance"):
        await run_compare(manager, job, case)
    report = case.compare_result
    assert report["mapping"] == "by_output_name" and not report["simulator_shape_verified"]
    assert report["failed_outputs"] == ["B"]
    assert report["tensors"]["A"]["pass"] and report["tensors"]["B"]["golden_shape"] == [1, 2]
    assert report["tensors"]["B"]["threshold"] == 0.99
    case.npu_report["sim_dumps"].append(str(folder / "unexpected.0.1.bin"))
    with pytest.raises(ValueError, match="未预期的输出"):
        await run_compare(manager, job, case)
    assert case.compare_result["mapping"] == "invalid" and case.compare_result["outputs"] == 0
    case.npu_report["sim_dumps"].pop()
    case.npu_report["sim_output_shapes"] = {"A": [2, 1], "B": [1, 2]}
    with pytest.raises(RuntimeError, match="A: shape_mismatch"):
        await run_compare(manager, job, case)
    assert case.compare_result["tensors"]["A"]["simulator_shape_matches"] is False
    assert case.compare_result["tensors"]["B"]["simulator_shape_matches"] is True


@pytest.mark.asyncio
@pytest.mark.skipif(os.environ.get("MGV_E2E_DOCKER") != "1", reason="requires both local MindCmd images")
async def test_real_platform_probe_requires_observed_target(pipeline):
    from app.harness.probe import RECIPES, probe_backend, load_probes

    manager, _ = pipeline
    good, other = await asyncio.gather(probe_backend(manager, "Hi3516CV610"),
                                       probe_backend(manager, "Hi3519DV500"))
    for result in (good, other):
        assert result["ok"] and result["precision"]["pass"], result
        assert result["requested_soc"] == result["observed_soc"]
        assert result["atc_toolkits"] and result["image_id"].startswith("sha256:")
    cached = await probe_backend(manager, "Hi3516CV610")
    assert cached["cached"] and cached["tested_at"] == good["tested_at"]
    wrong = await probe_backend(manager, "Hi3519DV500", good["image"])
    assert wrong["failure"] == "target_mismatch" and not wrong["ok"]
    assert wrong["observed_soc"] == "Hi3516CV610"
    assert load_probes()["Hi3519DV500"]["failure"] == "target_mismatch"
    from app.harness.probe import probe_evidence

    preserved = await probe_backend(manager, "Hi3519DV500")
    assert preserved["ok"] and preserved["cached"] and preserved["tested_at"] == other["tested_at"]
    results = await asyncio.gather(*(probe_backend(manager, target, recipe=recipe)
        for target in ("Hi3516CV610", "Hi3519DV500")
        for recipe in RECIPES if recipe != "conv"))
    for result in results:
        assert result["observed_soc"] == result["requested_soc"], result
        assert result["ok"], result
        assert len(result["precision"]["outputs"]) == (2 if result["recipe"] == "dual_output_conv" else 1)
        recipe = result["recipe"]
        if recipe in ("asymmetric_conv", "maxpool"):
            fixture = result["fixture"]
            expected = {
                "asymmetric_conv": ("Conv", [3, 3], [0, 0, 1, 1], [1, 4, 4, 6]),
                "maxpool": ("MaxPool", [2, 3], [0, 0, 0, 0], [1, 3, 4, 5]),
            }[recipe]
            node, = fixture["nodes"]
            kind, kernel, pads, shape = expected
            assert node["op_type"] == kind
            assert node["attributes"]["kernel_shape"] == kernel
            assert node["attributes"]["pads"] == pads
            assert node["attributes"]["strides"] == [2, 2]
            assert fixture["inputs"] == [{"name": "X", "shape": [1, 3, 8, 12], "dtype": "float32"}]
            assert fixture["outputs"] == [{"name": "Y", "shape": shape, "dtype": "float32"}]
            assert result["precision"]["outputs"]["Y"]["shape_matches"] is True
    assert len(probe_evidence("Hi3519DV500", other["image_id"])) == len(RECIPES)


@pytest.mark.asyncio
async def test_next_batch_requires_fresh_review_and_distinct_contract(pipeline):
    from app.harness.agents import discussion
    from app.stages.plan import plan_supplement
    from tests.support import RegressionLLM

    manager, _ = pipeline
    manager.llm = RegressionLLM()
    job_id = await manager.submit("Conv", {**options(), "mode": "full_auto", "force_discussion": True,
                                           "max_discussion_rounds": 1})
    await asyncio.wait_for(manager._tasks[job_id], 30)
    job = manager.jobs[job_id]
    assert job.cases[0].status == "passed"
    job.cases[0].harness_round = 1
    job.options["continuous"] = True
    with pytest.raises(ValueError, match="重复"):
        await plan_supplement(manager, job, "补测", continuous=True)
    records = discussion(manager.job_dir(job_id))
    assert [(m["batch"], m["version"]) for m in records if m["phase"] == "review"] == [(1, 1), (2, 2)]
