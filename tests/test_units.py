"""单测：DSL 校验 / 比对指标 / 分诊三场景 / 事件重放。纯本地，无 LLM/docker。"""
import asyncio
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import numpy as np
import pytest

from app.compare import compare_arrays
from app.core.events import EventStore
from app.core.runner import CASE_STAGES, STAGE_OPT, JobManager
from app.dsl.schema import validate_ir, OP_ALIASES


# ---------- DSL 校验 ----------
GOOD_IR = {
    "Case_Name": "t", "Case_Purpose": "p", "Framework": "onnx", "Opset": 13,
    "Model_Inputs": [{"Name": "X", "Shape": "1,3,8,8", "Data_Type": "float32",
                      "Data_Format": "Online", "Data_Range": [0, 1]}],
    "Model_Outputs": [{"Name": "Y", "Shape": "1,4,8,8", "Data_Type": "float32"}],
    "Nodes": [{
        "Node_Name": "conv1", "Op_Type": "Conv",
        "Inputs": [{"Name": "X", "Shape": "1,3,8,8", "Data_Type": "float32",
                    "Data_Format": "Online", "Data_Range": [0, 1]},
                   {"Name": "W", "Shape": "4,3,3,3", "Data_Type": "float32",
                    "Data_Format": "Offline", "Data_Range": [-1, 1]},
                   {"Name": "B", "Shape": "4", "Data_Type": "float32",
                    "Data_Format": "Offline", "Data_Range": [0, 0]}],
        "Outputs": [{"Name": "Y", "Shape": "1,4,8,8", "Data_Type": "float32"}],
        "Attributes": {"strides": [1, 1], "pads": [1, 1, 1, 1]},
    }],
}


def test_validate_ir_good():
    validate_ir(GOOD_IR)


def test_shape_contract_preserves_integer_values_for_agent_review():
    from app.dsl.contract import TensorSpec

    shape = {"name": "shape", "shape": [4], "dtype": "INT64", "values": [1, 4.0, 2, 4]}
    result = TensorSpec.model_validate(shape).model_dump(mode="json")["values"]
    assert result == [1, 4, 2, 4]
    assert all(type(value) is int for value in result)
    with pytest.raises(ValueError, match="固定数值必须为整数"):
        TensorSpec.model_validate({**shape, "values": [1, 4, 2.5, 4]})


def test_onnx_materializes_a_shared_reshape_constant_once():
    from app.dsl.ir2onnx import build_onnx, ConvertError

    x = {"Name": "X", "Shape": "1,2", "Data_Type": "float32", "Data_Format": "Online"}
    middle = {**x, "Name": "R"}
    out = {**x, "Name": "Y"}
    shape = {"Name": "S", "Shape": "2", "Data_Type": "int64", "Data_Format": "Offline", "Data_Value": [1, 2]}
    ir = {"Case_Name": "shared_shape", "Opset": 13, "Model_Inputs": ["X"], "Model_Outputs": ["Y"], "Nodes": [
        {"Node_Name": "r1", "Op_Type": "Reshape", "Inputs": [x, shape], "Outputs": [middle]},
        {"Node_Name": "r2", "Op_Type": "Reshape", "Inputs": [middle, {**shape}], "Outputs": [out]},
    ]}
    model, _ = build_onnx(ir)
    assert [tensor.name for tensor in model.graph.initializer] == ["S"]
    assert [node.input[1] for node in model.graph.node] == ["S", "S"]

    ir["Nodes"][1]["Inputs"][1]["Data_Value"] = [2, 1]
    with pytest.raises(ConvertError, match="共享离线张量的定义不一致"):
        build_onnx(ir)


def test_agent_admission_checks_reshape_shape_tensor_rank_and_length():
    from app.harness.agents import _admission

    shape = {"name": "S", "shape": [4], "dtype": "INT64", "values": [1, 4, 2, 4]}
    contract = {
        "opset": 13,
        "inputs": [{"name": "X", "shape": [1, 4, 8], "dtype": "FLOAT"}],
        "outputs": [{"name": "Y", "shape": [1, 4, 2, 4], "dtype": "FLOAT"}],
        "initializers": [shape],
        "nodes": [{"op": "Reshape", "inputs": ["X", "S"], "outputs": ["Y"], "attrs": {}}],
    }
    _admission(contract)
    shape["shape"] = [1, 4, 2, 4]
    with pytest.raises(ValueError, match="一维 INT64"):
        _admission(contract)
    shape["shape"] = [3]
    with pytest.raises(ValueError, match="形状向量长度"):
        _admission(contract)


def test_validate_ir_alias():
    ir = json.loads(json.dumps(GOOD_IR))
    ir["Nodes"][0]["Op_Type"] = "relu"
    assert OP_ALIASES.get("relu") == "Relu"


def test_validate_ir_bad_shape_str():
    ir = json.loads(json.dumps(GOOD_IR))
    ir["Model_Inputs"][0]["Shape"] = "1,3,x,8"
    with pytest.raises(Exception):
        validate_ir(ir)


def test_validate_ir_unknown_op():
    ir = json.loads(json.dumps(GOOD_IR))
    ir["Nodes"][0]["Op_Type"] = "NotAnOp"
    with pytest.raises(Exception):
        validate_ir(ir)


def test_validate_ir_dangling_input():
    ir = json.loads(json.dumps(GOOD_IR))
    ir["Nodes"][0]["Inputs"][0]["Name"] = "MISSING"
    with pytest.raises(Exception):
        validate_ir(ir)


# ---------- 比对指标 ----------
def test_compare_pass():
    rng = np.random.default_rng(7)
    a = rng.standard_normal(1000).astype(np.float32)
    b = a + rng.standard_normal(1000).astype(np.float32) * 1e-4
    r = compare_arrays(a, b)
    assert r["pass"] and r["cosine"] > 0.999
    assert len(r["top5"]) == 5 and "abs_diff" in r["top5"][0]


def test_compare_fail():
    a = np.ones(100, dtype=np.float32)
    b = np.linspace(0, 1, 100, dtype=np.float32)
    r = compare_arrays(a, b)
    assert not r["pass"] and r["cosine"] < 0.95


def test_compare_mismatch():
    r = compare_arrays(np.zeros(10, np.float32), np.zeros(5, np.float32))
    assert r["size_mismatch"] is True and not r["pass"]


def test_compare_applies_elementwise_tolerance_even_when_cosine_passes():
    golden = np.array([0.0, 100.0])
    actual = np.array([0.02, 102.0])
    assert compare_arrays(golden, actual)["pass"]
    strict = compare_arrays(golden, actual, atol=0.01, rtol=0.03)
    assert strict["cosine"] > 0.999 and not strict["pass"]
    assert strict["values_over_tolerance"] == 1
    assert strict["reason"] == "elementwise_tolerance"
    assert compare_arrays(golden, actual, atol=0.02, rtol=0.03)["pass"]
    assert compare_arrays(golden, golden, threshold=1)["pass"]


@pytest.mark.parametrize(("golden", "actual", "reason"), [
    ([float("nan")], [0.0], "nonfinite"), ([0.0], [float("inf")], "nonfinite"),
    ([], [], "empty_output"), ([0.0, 1.0], [0.0], "size_mismatch"),
])
def test_compare_rejects_invalid_data_before_evaluating_rules(golden, actual, reason):
    result = compare_arrays(np.array(golden), np.array(actual), atol=0.1)
    assert not result["pass"] and result["reason"] == reason
    assert result["values_over_tolerance"] is None


# ---------- 分诊 ----------
def test_triage_mapping():
    gen = next(s for s in CASE_STAGES if s["name"] == "generate")
    atc = next(s for s in CASE_STAGES if s["name"] == "atc_compile")
    cmp_ = next(s for s in CASE_STAGES if s["name"] == "compare")
    assert gen["triage"] == "generator_fault"
    assert atc["triage"] == "suspected_defect"
    assert cmp_["triage"] == "suspected_defect"


def test_stage_opt_keys():
    # 每个 stage 的开关键必须是合法 options 键
    for s in CASE_STAGES:
        assert STAGE_OPT.get(s["name"]), s["name"]


# ---------- 事件溯源（重放顺序/幂等游标）----------
def test_event_store_replay_order():
    async def run():
        with tempfile.TemporaryDirectory() as d:
            store = EventStore(Path(d) / "t.db")
            await store.open()
            ids = []
            for i in range(50):
                store.emit("job1", "case.created", {"i": i})
            # 等写入队列真正排空（store._last_id 追平），不再依赖固定 sleep
            for _ in range(200):
                if store._last_id >= 50:
                    break
                await asyncio.sleep(0.05)
            assert store._last_id >= 50, "事件未全部落库"
            evs = await store.replay(since=0, job_id="job1")
            ids = [e.id for e in evs]
            assert ids == sorted(ids), "重放必须 id 升序"
            assert len(evs) == 50
            # since 续传
            evs2 = await store.replay(since=ids[24], job_id="job1")
            assert [e.id for e in evs2] == ids[25:]
            await store.close()
    asyncio.run(run())


def test_event_payload_survives_json():
    ev_payload = {"中文": "测试", "n": 3.14}
    assert json.loads(json.dumps(ev_payload)) == ev_payload


def test_cases_table_migrates_rebuild_prompt():
    """旧库升级：cases 表自动补 rebuild_prompt 列。"""
    async def run():
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "t.db"
            old = sqlite3.connect(db)
            old.executescript(
                "CREATE TABLE cases(case_id TEXT PRIMARY KEY, job_id TEXT, name TEXT,"
                " intent TEXT, status TEXT, attempt INTEGER, seq INTEGER);")
            old.execute("INSERT INTO cases VALUES('c1','j1','n','i','passed',0,0)")
            old.commit()
            old.close()
            store = EventStore(db)
            await store.open()  # 触发迁移
            cur = await store._db.execute("SELECT rebuild_prompt FROM cases WHERE case_id='c1'")
            assert (await cur.fetchone())[0] == ""
            await store.close()
    asyncio.run(run())


def test_recover_preserves_rebuild_prompt():
    """重启恢复链路：case.created 事件带 rebuild_prompt → 重建 Case 不丢。"""
    async def run():
        with tempfile.TemporaryDirectory() as d:
            store = EventStore(Path(d) / "t.db")
            await store.open()
            await store._db.execute(
                "INSERT INTO jobs(job_id, prompt, status, params, created_ts)"
                " VALUES('j1', '测试需求', 'completed', '{}', 0)")
            await store._db.commit()
            store.emit("j1", "case.created",
                       {"case_id": "c1", "name": "conv", "intent": "验证 Conv+Relu",
                        "seq": 0, "rebuild_prompt": "构建 1x3x32x32 Conv3x3+Relu 子模型"},
                       case_id="c1")
            await asyncio.sleep(0.3)
            await store.close()

            # 新 store 模拟重启 + JobManager.recover_on_startup
            store2 = EventStore(Path(d) / "t.db")
            await store2.open()
            mgr = JobManager(store2, None, None)
            await mgr.recover_on_startup()
            job = mgr.jobs["j1"]
            assert job.cases and job.cases[0].rebuild_prompt == \
                "构建 1x3x32x32 Conv3x3+Relu 子模型"
            await store2.close()
    asyncio.run(run())


@pytest.mark.asyncio
async def test_manual_task_runs_configured_pipeline_and_recovers(tmp_path):
    import httpx
    from fastapi import FastAPI

    from app.api.jobs import create_jobs_router
    from app.core.runner import Job

    class CoverageLLM:
        async def chat(self, messages, **_):
            plan = json.loads(messages[-1]["content"])
            assert plan["plan"][0]["task"] == "补测边界"
            return '{"summary":"覆盖部分需求","covered":["最小输入"],"gaps":["最大输入"],"suggestions":[]}'

    store = EventStore(tmp_path / "test.db")
    await store.open()
    try:
        mgr = JobManager(store, CoverageLLM(), None)
        opts = {"do_atc": False, "do_funcsim": False, "do_analyze": False}
        mgr.jobs["j"] = Job("j", "测试输入边界", status="cancelled", options=opts)
        mgr.jobs["j"].token.cancel()
        await mgr._db_write(
            "INSERT INTO jobs(job_id, prompt, status, params, created_ts) VALUES(?,?,?,?,?)",
            ("j", "测试输入边界", "cancelled", "{}", 0),
        )
        executed = []

        def implementation(stage_name):
            async def run(*_):
                executed.append(stage_name)
            return run

        for stage in CASE_STAGES:
            mgr.register_stage(stage["name"], implementation(stage["name"]))
        app = FastAPI()
        app.include_router(create_jobs_router(lambda: mgr, lambda: store))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post("/api/jobs/j/tasks", json={"name": "  ", "intent": "目标"})
            assert response.status_code == 422
            response = await client.post("/api/jobs/j/tasks", json={"name": " 补测边界 ", "intent": "最小输入"})
            assert response.status_code == 201
            case_id = response.json()["case_id"]
            await mgr._tasks["j"]
            assert executed == ["generate", "ir_check", "onnx_build", "golden"]
            response = await client.post("/api/jobs/j/coverage")
            assert response.status_code == 200
            assert response.json()["case_ids"] == [case_id]
            assert response.json()["gaps"] == ["最大输入"]

        for _ in range(100):
            if any(ev.type == "job.completed" for ev in await store.replay(job_id="j")):
                break
            await asyncio.sleep(.01)
        restored = JobManager(store, None, None)
        await restored.recover_on_startup()
        snapshot = await restored.job_snapshot("j")
        assert snapshot["status"] == "completed"
        assert snapshot["cases"][0]["task"] == "补测边界"
        assert snapshot["cases"][0]["status"] == "passed"
        assert snapshot["coverage"]["case_ids"] == [case_id]
    finally:
        await store.close()


def test_ir_compact_graph_keeps_data_flow():
    from app.api.graph import ir_to_dot

    ir = {
        "Model_Inputs": [{"Name": "x", "Shape": "1x3"}],
        "Model_Outputs": [{"Name": "y", "Shape": "1x3"}],
        "Nodes": [{
            "Node_Name": 'add"1', "Op_Type": "Add",
            "Inputs": ["x", "weights"], "Outputs": ["y"],
            "Attributes": [{"Name": "axis", "Value": 1}],
        }],
    }
    compact, detailed = ir_to_dot(ir, compact=True), ir_to_dot(ir)
    assert r'"IN::x" -> "add\"1"' in compact
    assert r'"add\"1" -> "OUT::y"' in compact
    assert "P::weights" not in compact and "axis=1" not in compact and "1x3" not in compact
    assert "P::weights" in detailed and "axis=1" in detailed and "1x3" in detailed


@pytest.mark.asyncio
async def test_scenario_plan_supplement_and_prompt_history(tmp_path, monkeypatch):
    import httpx
    from fastapi import FastAPI

    from app import config
    from app.api.jobs import create_jobs_router
    from app.core import runner

    class Planner:
        async def chat(self, messages, on_delta=None, **_):
            user = messages[-1]["content"]
            if user.startswith("{"):
                assert "额外的输入" in json.loads(user)["prompt"]
                return json.dumps({"cases": [
                    {"name": "same", "intent": "重复已有", "rebuild_prompt": "基础模型"},
                    {"name": "extra", "intent": "额外覆盖", "gap": "维度", "rebuild_prompt": "建立额外模型"},
                    {"name": "extra", "intent": "另一项", "gap": "类型", "rebuild_prompt": "另一项生成要求"},
                ]}, ensure_ascii=False)
            return json.dumps({"cases": [{"name": "same", "intent": "验证", "rebuild_prompt": "基础模型"}]},
                              ensure_ascii=False)

    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(runner, "JOBS_DIR", tmp_path / "jobs")
    store = EventStore(tmp_path / "test.db")
    await store.open()
    try:
        mgr = JobManager(store, Planner(), None)

        async def generate(manager, job, case):
            path = manager.case_dir(job, case) / "generate"
            path.mkdir(parents=True)
            (path / "prompt.txt").write_text(case.rebuild_prompt, "utf-8")
            return {"prompt": case.rebuild_prompt}

        mgr.register_stage("generate", generate)

        async def noop(*_):
            pass

        mgr.register_stage("ir_check", noop)
        mgr.register_stage("onnx_build", noop)
        app = FastAPI()
        app.include_router(create_jobs_router(lambda: mgr, lambda: store))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/scenarios")
            assert {"边界值", "常用参数"} <= {item["name"] for item in response.json()}
            body = {"name": "自定义场景", "prompts": ["覆盖最小值", "覆盖最大值"]}
            scenario = await client.post("/api/scenarios", json=body)
            assert scenario.status_code == 201
            assert (await client.post("/api/scenarios", json=body)).status_code == 409
            response = await client.post("/api/jobs", json={
                "prompt": "用户的基础需求", "scenario_ids": [scenario.json()["id"]],
                "options": {"do_golden": False, "do_atc": False, "do_funcsim": False, "do_analyze": False},
            })
            job_id = response.json()["job_id"]
            await mgr._tasks[job_id]
            first, low, high = mgr.jobs[job_id].cases
            assert [first.name, low.name, high.name] == ["same", "自定义场景 · same", "自定义场景 · same-2"]
            assert "覆盖最小值" in low.rebuild_prompt and "覆盖最大值" in high.rebuild_prompt

            path = f"/api/jobs/{job_id}"
            response = await client.post(path + "/supplement/preview", json={"prompt": "覆盖额外的输入"})
            preview = response.json()
            assert [item["display_name"] for item in preview["candidates"]] == ["用例补充 · extra", "用例补充 · extra-2"]
            assert len(mgr.jobs[job_id].cases) == 3
            payload = {"token": preview["token"], "indexes": [1]}
            response = await client.post(path + "/supplement/apply", json=payload)
            assert response.status_code == 201
            await mgr._tasks[job_id]
            assert mgr.jobs[job_id].cases[-1].name == "用例补充 · extra-2"
            assert (await client.post(path + "/supplement/apply", json=payload)).status_code == 409

            rerun = await client.post(path + f"/cases/{first.case_id}/rerun", json={"prompt": "编辑后的模型"})
            assert rerun.status_code == 200
            await mgr._tasks[job_id]
            detail = await client.get(path + f"/cases/{first.case_id}/stages/generate?attempt=0")
            assert detail.status_code == 200
            assert detail.json()["info"]["summary"]["prompt"] == "基础模型"
            assert first.attempt == 1

        for _ in range(100):
            events = await store.replay(job_id=job_id)
            if sum(e.type == "job.completed" for e in events) == 3:
                break
            await asyncio.sleep(.01)
        restored = JobManager(store, None, None)
        await restored.recover_on_startup()
        past = restored.jobs[job_id].cases[0]
        assert past.rebuild_prompt == "编辑后的模型"
        assert past.history[0]["prompt"] == "基础模型"
        assert past.history[0]["status"] == "passed"
    finally:
        await store.close()


def test_atc_log_records_keep_newlines_and_progress():
    from app.tools.mindcmd_adapter import _publish_log_lines

    chunks = []
    _publish_log_lines([b"compile started\r", b"", b"10%\r100%", b"compile done"], chunks.append)
    assert chunks == ["compile started\n\n100%\ncompile done"]


@pytest.mark.asyncio
async def test_docker_settings_apply_to_new_jobs(tmp_path, monkeypatch):
    import httpx
    from fastapi import FastAPI

    from app import config
    from app.api import settings
    from app.core import runner

    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(runner, "JOBS_DIR", tmp_path / "jobs")
    inspected = []

    async def docker_output(*_):
        return "24.0"

    async def resolve_image(image):
        inspected.append(image)
        return "sha256:example"

    async def noop(*_):
        pass

    monkeypatch.setattr(settings, "docker_output", docker_output)
    monkeypatch.setattr(settings, "resolve_image", resolve_image)
    manager = JobManager(EventStore(tmp_path / "test.db"), None, None)
    monkeypatch.setattr(manager, "_run_job", noop)
    first = await manager.submit("first")
    app = FastAPI()
    app.include_router(settings.create_settings_router())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        for image in ("--bad", "contains spaces", ""):
            response = await client.put("/api/settings", json={"npu": {"image": image}})
            assert response.status_code == 422
        image = "registry.local:5000/repo/mindcmd:latest"
        response = await client.post("/api/settings/test-docker", json={"image": image})
        assert response.json()["image_id"] == "sha256:example"
        assert inspected == [image]
        response = await client.put("/api/settings", json={"npu": {"image": image}})
        assert response.status_code == 200
    second = await manager.submit("second")
    assert manager.jobs[first].options["docker_image"] == config.DEFAULTS["npu"]["image"]
    assert manager.jobs[second].options["docker_image"] == image
    with pytest.raises(ValueError, match="指令仿真"):
        await manager.submit("invalid", {"do_atc": False, "do_funcsim": True})
    with pytest.raises(ValueError, match="生成 ONNX"):
        await manager.submit("invalid", {"do_convert": False})
    await asyncio.gather(manager._tasks[first], manager._tasks[second])


def test_conv_groups_alias_uses_onnx_group_attribute():
    from copy import deepcopy
    from app.dsl.ir2onnx import build_onnx, ConvertError

    ir = deepcopy(GOOD_IR)
    ir["Model_Inputs"][0]["Shape"] = "1,4,8,8"
    node = ir["Nodes"][0]
    node["Inputs"][0]["Shape"] = "1,4,8,8"
    node["Inputs"][1]["Shape"] = "4,2,3,3"
    node["Attributes"]["groups"] = 2
    model, _ = build_onnx(ir)
    attrs = {item.name: item for item in model.graph.node[0].attribute}
    assert attrs["group"].i == 2 and "groups" not in attrs
    node["Attributes"]["group"] = 1
    with pytest.raises(ConvertError, match="冲突"):
        build_onnx(ir)


def test_pad_and_negative_axis_concat_match_reference_shapes():
    import onnxruntime as ort
    from app.dsl.ir2onnx import build_onnx

    x = {"Name": "X", "Shape": "1,2", "Data_Type": "float32", "Data_Format": "Online"}
    pads = {"Name": "P", "Shape": "4", "Data_Type": "int64", "Data_Format": "Offline",
            "Data_Value": [0, 1, 0, 2]}
    padded = {"Name": "Z", "Shape": "1,5", "Data_Type": "float32"}
    y = {"Name": "Y", "Shape": "1,7", "Data_Type": "float32"}
    ir = {"Case_Name": "pad-concat", "Case_Purpose": "非对称填充和负轴拼接", "Framework": "onnx",
          "Opset": 13, "Model_Inputs": [x], "Model_Outputs": [y], "Nodes": [
              {"Node_Name": "pad", "Op_Type": "Pad", "Inputs": [x, pads], "Outputs": [padded],
               "Attributes": {"mode": "constant"}},
              {"Node_Name": "concat", "Op_Type": "Concat", "Inputs": [padded, x], "Outputs": [y],
               "Attributes": {"axis": -1}},
          ]}
    model, _ = build_onnx(validate_ir(ir))
    session = ort.InferenceSession(model.SerializeToString(), providers=["CPUExecutionProvider"])
    result, = session.run(None, {"X": np.array([[2, 4]], dtype=np.float32)})
    np.testing.assert_array_equal(result, [[0, 2, 4, 0, 0, 2, 4]])


def test_offline_initializer_is_not_sampled_or_overridden(tmp_path):
    from copy import deepcopy
    import onnx
    from app.dsl.golden import run_golden
    from app.dsl.ir2onnx import convert

    ir = deepcopy(GOOD_IR)
    weights = ir["Nodes"][0]["Inputs"][1]
    weights["Data_Value"] = 1.0
    ir["Model_Inputs"].append(weights.copy())
    model_path = convert(ir, tmp_path)
    model = onnx.load(model_path)
    assert [item.name for item in model.graph.input] == ["X"]
    assert {path.name for path in (tmp_path / "input").iterdir()} == {"X.npy", "X.bin"}

    # Older models allowed a caller to override W through a duplicate input.
    model.graph.input.append(onnx.helper.make_tensor_value_info("W", onnx.TensorProto.FLOAT, [4, 3, 3, 3]))
    onnx.save(model, model_path)
    inputs = {"X": np.ones((1, 3, 8, 8), dtype=np.float32), "W": np.zeros((4, 3, 3, 3), dtype=np.float32)}
    outputs = run_golden(model_path, inputs, tmp_path / "golden")
    assert outputs["Y"][0, 0, 4, 4] == 27

    import onnxruntime as ort
    from app.stages.reference_diagnostics import initializer_finding
    settings = ort.SessionOptions()
    settings.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    historical, = ort.InferenceSession(str(model_path), settings, providers=["CPUExecutionProvider"]).run(None, inputs)
    historical_artifacts = {"golden/Y.npy": historical, **{
        f"onnx_build/input/{name}.npy": value for name, value in inputs.items()
    }}
    evidence = initializer_finding(model_path.read_bytes(), historical_artifacts.get, ["Y"])
    assert evidence["code"] == "initializer_override_confirmed"


def test_reference_diagnostics_identify_zero_tolerance():
    from app.stages.reference_diagnostics import zero_tolerance_findings

    result = {"reason": "elementwise_tolerance", "cosine": 0.999998, "threshold": 0.95,
              "max_abs": 0.000485, "values_over_tolerance": 12, "atol": 0, "rtol": 0}
    findings = list(zero_tolerance_findings({"tensors": {"Y": result}}))
    assert findings[0]["code"] == "exact_tolerance" and "误差为 0" in findings[0]["message"]
    assert not list(zero_tolerance_findings({"tensors": {"Y": {**result, "atol": 0.001}}}))


def test_atc_preflight_checks_golden_input_bytes(tmp_path):
    from app.stages.npu import _validate_input_pair
    from app.tools.mindcmd_adapter import ToolError

    binary = tmp_path / "X.bin"
    data = np.arange(6, dtype=np.float32).reshape(2, 3)
    np.save(binary.with_suffix(".npy"), data)
    data.tofile(binary)
    _validate_input_pair(binary)
    (data + 1).tofile(binary)
    with pytest.raises(ToolError, match="数值不一致"):
        _validate_input_pair(binary)
    np.save(binary.with_suffix(".npy"), data.astype(np.int32))
    with pytest.raises(ToolError, match="FP32"):
        _validate_input_pair(binary)


@pytest.mark.parametrize(("exit_code", "lines", "status", "reason"), [
    (0, ["Invoke ATC failed"], "conversion_rejected", "Invoke ATC failed"),
    (1, ["Run atc failed"], "conversion_rejected", "Run atc failed"),
    (0, ["Run atc successfully", "Run funcsim failed"], "simulation_failed", "Run funcsim failed"),
    (1, ["Run atc successfully", "[ERROR][oneclick] package failed"], "tool_failed", "package failed"),
    (1, ["[ERROR][oneclick] unsupported archive"], "tool_failed", "unsupported archive"),
    (0, ["Run atc successfully", "funcsim error: failed to generate dump"], "simulation_failed", "generate dump"),
    (0, ["Run atc successfully", "funcsim error reporting enabled"], None, None),
])
def test_oneclick_failure_classification(tmp_path, exit_code, lines, status, reason):
    from app.tools.mindcmd_adapter import _oneclick_failure

    log = tmp_path / "oneclick.log"
    log.write_text("\n".join(lines))
    failure = _oneclick_failure(log, exit_code)
    if status is None:
        assert failure is None
    else:
        assert failure.status == status
        assert reason in str(failure)
