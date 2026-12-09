"""HTTP regressions for lifecycle, artifacts, export, settings and event replay."""
import asyncio
from contextlib import aclosing
import io
from pathlib import Path
import shutil
import zipfile

from fastapi import FastAPI
import httpx
import numpy as np
import pytest

from app import config
from app.api import artifacts, events, graph, harness, jobs, seeds, settings
from app.core import runner
from app.core.events import EventStore
from tests.support import RegressionLLM

CPU_OPTIONS = {"do_golden": True, "do_atc": False, "do_funcsim": False, "do_analyze": False}


@pytest.fixture
async def api(tmp_path, monkeypatch):
    folder = tmp_path / "jobs"
    for module in (artifacts, graph, runner):
        monkeypatch.setattr(module, "JOBS_DIR", folder)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(config, "ENV_FILE", tmp_path / ".env")
    monkeypatch.delenv("INTERN_API_KEY", raising=False)
    store = EventStore(tmp_path / "jobs.db")
    await store.open()
    manager = runner.JobManager(store, RegressionLLM(), None)
    app = FastAPI()
    app.include_router(jobs.create_jobs_router(lambda: manager, lambda: store))
    app.include_router(events.create_events_router(lambda: store))
    app.include_router(artifacts.create_artifacts_router())
    app.include_router(graph.create_graph_router())
    app.include_router(settings.create_settings_router())
    app.include_router(harness.create_harness_router(lambda: manager))
    app.include_router(seeds.create_seed_router(lambda: manager))
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            yield client, manager, store
    finally:
        await manager.shutdown()
        await store.close()


async def submit(client, manager, description, *, finish=True):
    response = await client.post("/api/jobs", json={"prompt": description, "options": CPU_OPTIONS})
    assert response.status_code == 200
    job_id = response.json()["job_id"]
    task = manager._tasks.get(job_id)
    if finish and task is not None:
        await asyncio.wait_for(task, 20)
    return job_id


@pytest.mark.asyncio
async def test_job_lifecycle_through_http(api):
    client, manager, store = api
    entered = asyncio.Event()
    release = asyncio.Event()
    next_stage = asyncio.Event()

    async def generate(*_):
        entered.set()
        await release.wait()

    async def ir_check(*_):
        next_stage.set()
        await asyncio.Event().wait()

    manager.register_stage("generate", generate)
    manager.register_stage("ir_check", ir_check)
    job = await submit(client, manager, "暂停恢复回归", finish=False)
    path = "/api/jobs/" + job
    task = manager._tasks[job]
    await asyncio.wait_for(entered.wait(), 3)
    assert (await client.delete(path)).status_code == 409
    assert (await client.post(path + "/pause")).status_code == 200
    assert (await client.post(path + "/pause")).status_code == 409
    release.set()
    await asyncio.sleep(.25)
    assert not next_stage.is_set()
    paused = await client.get("/api/jobs", params={"status": "paused", "q": "恢复回归"})
    assert [item["job_id"] for item in paused.json()] == [job]
    assert (await client.post(path + "/resume")).status_code == 200
    await asyncio.wait_for(next_stage.wait(), 3)
    assert (await client.post(path + "/cancel")).status_code == 200
    await asyncio.wait_for(task, 3)
    snapshot = (await client.get(path)).json()
    assert snapshot["status"] == "cancelled"
    assert snapshot["cases"][0]["status"] == "cancelled"
    assert snapshot["cases"][0]["retry_used"] == 0
    await store._write_q.join()
    assert (await client.delete(path)).status_code == 200
    assert (await client.get(path)).status_code == 404
    assert (await client.get(path + "/download")).status_code == 404


@pytest.mark.asyncio
async def test_graph_artifact_preview_and_fresh_export(api):
    client, manager, _ = api
    job_id = await submit(client, manager, "产物与图")
    job = manager.jobs[job_id]
    case = job.cases[0]
    assert case.status == "passed", case.stages
    base = f"/api/jobs/{job_id}"
    root = manager.job_dir(job_id)
    location = manager.case_dir(job, case)
    graph_url = f"{base}/cases/{case.case_id}/graph"
    dot = await client.get(graph_url, params={"format": "dot", "compact": True})
    assert dot.status_code == 200 and "digraph IR" in dot.text and "P::W" not in dot.text
    full = await client.get(graph_url, params={"format": "dot"})
    assert "P::W" in full.text
    assert (await client.get(graph_url, params={"attempt": 100})).status_code == 404
    (location / "sample.dot").write_text("digraph Sample { a -> b; }", "utf-8")
    if shutil.which("dot"):
        response = await client.get(graph_url, params={"compact": True})
        assert response.status_code == 200 and "svg" in response.headers["content-type"]
        rendered = await client.get(base + "/render-dot", params={"path": str((location / "sample.dot").relative_to(root))})
        assert rendered.status_code == 200 and "<svg" in rendered.text

    stage = await client.get(f"{base}/cases/{case.case_id}/stages/onnx_build")
    found = {Path(item["path"]).name: item["path"] for item in stage.json()["files"]}
    assert {"model.onnx", "X.npy", "X.bin", "ir.json"} <= found.keys()
    for name, kind in (("X.npy", "npy"), ("X.bin", "bin-f32"), ("ir.json", "json")):
        result = await client.get(base + "/files", params={"path": found[name]})
        assert result.status_code == 200 and result.json()["kind"] == kind
    np.save(root / "empty.npy", np.empty(0, dtype=np.float32))
    np.array([1.0, np.nan, np.inf], dtype=np.float32).tofile(root / "nonfinite.bin")
    empty = await client.get(base + "/files", params={"path": "empty.npy"})
    assert empty.status_code == 200 and empty.json()["head16"] == [] and empty.json()["min"] is None
    nonfinite = await client.get(base + "/files", params={"path": "nonfinite.bin"})
    assert nonfinite.status_code == 200 and nonfinite.json()["head"] == [1, None, None]
    onnx = await client.get(base + "/files", params={"path": found["model.onnx"], "mode": "download"})
    assert onnx.content == (root / found["model.onnx"]).read_bytes()
    assert (await client.get(base + "/files", params={"path": "missing.txt"})).status_code == 404
    assert (await client.get(base + "/files", params={"path": "../settings.json"})).status_code == 400
    assert (await client.get(base + "/render-dot", params={"path": found["ir.json"]})).status_code == 400

    def names(response):
        assert response.status_code == 200
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            return set(archive.namelist())
    before = names(await client.get(base + "/download"))
    (root / "after-first-export.txt").write_text("new report", "utf-8")
    text = await client.get(base + "/files", params={"path": "after-first-export.txt"})
    assert text.text == "new report"
    after = names(await client.get(base + "/download"))
    assert "after-first-export.txt" not in before and "after-first-export.txt" in after


@pytest.mark.asyncio
async def test_event_cursor_replay_and_live_delivery(api):
    client, manager, store = api
    job_id = await submit(client, manager, "事件回放")
    await store._write_q.join()
    response = await client.get("/api/events/replay", params={"job_id": job_id})
    history = response.json()
    assert history[0]["type"] == "job.submitted" and history[-1]["type"] == "job.completed"
    ids = [row["id"] for row in history]
    assert ids == sorted(set(ids))
    cursor = ids[-2]
    incremental = await client.get("/api/events/replay", params={"job_id": job_id, "since": cursor})
    assert [row["id"] for row in incremental.json()] == ids[-1:]
    stream = store.stream(job_id=job_id, since=cursor)
    async with aclosing(stream):
        assert (await asyncio.wait_for(anext(stream), 3)).id == ids[-1]
        store.emit("unrelated", "stage.log", {"line": "outside"})
        store.emit(job_id, "stage.log", {"line": "after cursor"})
        live = await asyncio.wait_for(anext(stream), 3)
        assert live.id > ids[-1] and live.payload["line"] == "after cursor"


@pytest.mark.asyncio
async def test_settings_secret_preserved_and_local_checks(api):
    client, _, _ = api
    response = await client.put("/api/settings", json={"llm": {"api_key": "fixture-local-key"}})
    assert response.json()["llm"]["api_key"] is True
    assert "fixture-local-key" not in response.text
    response = await client.put("/api/settings", json={"llm": {"api_key": True, "temperature": 0.3}})
    assert response.status_code == 200 and config.load_api_key() == "fixture-local-key"
    await client.put("/api/settings", json={"llm": {"api_key": ""}})
    check = await client.post("/api/settings/test-llm")
    assert check.json()["ok"] is False and "未配置" in check.json()["error"]
    invalid = await client.post("/api/settings/test-docker", json={"image": "--bad"})
    assert invalid.status_code == 422


@pytest.mark.asyncio
async def test_seed_upload_and_exact_reproduction(api):
    from app.dsl.ir2onnx import build_onnx
    from tests.test_units import GOOD_IR

    client, manager, _ = api
    model, _ = build_onnx(GOOD_IR, seed=7)
    raw = model.SerializeToString()
    assert (await client.post("/api/uploads", content=b"invalid ONNX")).status_code == 422
    response = await client.post("/api/uploads?name=seed.onnx", content=raw)
    assert response.status_code == 201, response.text
    summary = response.json()
    assert summary["runnable"] and summary["operators"][0]["type"] == "Conv"
    assert (await client.post("/api/uploads/missing/run", json={})).status_code == 404
    run = await client.post(f"/api/uploads/{summary['seed_id']}/run", json={})
    assert run.status_code == 202, run.text
    job_id = run.json()["job_id"]
    await asyncio.wait_for(manager._tasks[job_id], 30)
    snapshot = (await client.get(f"/api/jobs/{job_id}")).json()
    case = snapshot["cases"][0]
    assert case["status"] == "passed", case
    assert set(case["stages"]) == {"onnx_build", "golden"}
    assert snapshot["options"]["model_source"]["model_sha256"] == summary["seed_id"]
    case_path = f"/api/jobs/{job_id}/cases/{case['case_id']}"
    response = await client.get(case_path + "/reproduction.zip?attempt=0")
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.read("model.onnx") == raw
        assert {"input/X.npy", "input/X.bin", "manifest.json"} <= set(archive.namelist())
    replay = await client.post(case_path + "/reproduce?attempt=0")
    assert replay.status_code == 202, replay.text
    replica = replay.json()["job_id"]
    await asyncio.wait_for(manager._tasks[replica], 30)
    copy = (await client.get(f"/api/jobs/{replica}")).json()
    assert copy["cases"][0]["status"] == "passed"
    assert copy["options"]["model_source"]["input_sha256"] == snapshot["options"]["model_source"]["input_sha256"]
    assert copy["options"]["model_source"]["job_id"] == job_id


@pytest.mark.asyncio
async def test_scenario_revisions_and_multiturn_confirmed_plan(api):
    import json

    client, manager, _ = api
    item = {"name": "CV610 分辨率", "prompts": ["确认已明确描述的端点"],
            "targets": ["Hi3516CV610"], "operators": ["Conv"], "source": "本地验收记录"}
    entry = (await client.post("/api/scenarios", json=item)).json()
    updated = (await client.put(f"/api/scenarios/{entry['id']}", json={
        **item, "version": entry["version"], "expected": "单节点 Conv 输出有效",
    })).json()
    assert updated["version"] == 2
    assert (await client.put(f"/api/scenarios/{entry['id']}", json={**item, "version": 1})).status_code == 409
    history = (await client.get(f"/api/scenarios/{entry['id']}/versions")).json()
    assert [row["version"] for row in history] == [2, 1]

    scope = {
        "resolutions": [[8, 12]], "input_channels": [2], "output_channels": [2],
        "kernel_sizes": [1], "strides": [1], "dilations": [1], "groups": [1], "paddings": ["same"],
    }

    class Planner:
        async def chat(self, messages, **options):
            assert options["structured"]
            if messages[-1]["content"] == "尺寸 8×12":
                assert messages[-3]["content"] == "验证 Conv"
                assert "请确认尺寸" in messages[-2]["content"]
                return json.dumps({"sweep": scope, "clarifications": []})
            assert "CV610 分辨率" not in messages[0]["content"]
            return json.dumps({"sweep": None, "clarifications": ["请确认尺寸"]})

    manager.llm = Planner()
    reply = (await client.post("/api/harness/plan", json={
        "description": "验证 Conv", "scenario_ids": [entry["id"]],
    })).json()
    assert reply["excluded_scenarios"] == [item["name"]]
    reply = (await client.post("/api/harness/plan", json={
        "description": "尺寸 8×12", "session_id": reply["session_id"],
    })).json()
    assert reply["description"] == "验证 Conv" and reply["sweep"] == scope
    payload = {"description": "验证 Conv", "plan_id": reply["session_id"], "campaign": {"sweep": scope}}
    altered = {**payload, "campaign": {"sweep": {**scope, "strides": [2]}}}
    assert (await client.post("/api/harness/run", json=altered)).status_code == 422
    accepted = await client.post("/api/harness/run", json=payload)
    assert accepted.status_code == 202, accepted.text
    job_id = accepted.json()["job_id"]
    await asyncio.wait_for(manager._tasks[job_id], 30)
    before = await manager.job_snapshot(job_id)
    extended = {**scope, "resolutions": [[8, 12], [12, 16]]}
    assert (await client.post(f"/api/harness/{job_id}/extend", json={"sweep": {
        **scope, "resolutions": [[1, 1]]}, "max_cases": 4})).status_code == 409
    assert (await client.post(f"/api/harness/{job_id}/extend", json={
        "sweep": extended, "max_cases": 4,
    })).status_code == 202
    await asyncio.wait_for(manager._tasks[job_id], 30)
    after = await manager.job_snapshot(job_id)
    assert after["cases"][0]["case_id"] == before["cases"][0]["case_id"]
    assert after["cases"][0]["attempt"] == 0 and after["cases"][1]["harness_round"] == 2

@pytest.mark.asyncio
async def test_harness_uses_all_selected_platform_profiles(api, monkeypatch):
    client, manager, _ = api
    names = ["Hi3519DV500", "Hi3516CV610", "FixtureThird"]
    settings_response = await client.put("/api/settings", json={
        "npu": {"profiles": {"FixtureThird": {"image": "fixture/third:1"}}},
    })
    assert settings_response.status_code == 200
    assert set((await client.get("/api/harness/platforms")).json()) == set(names)
    planned = await client.post("/api/harness/plan", json={"description": "验证 Conv 8×12", "targets": names})
    assert planned.status_code == 200, planned.text
    plan = planned.json()
    assert plan["targets"] == names and plan["images"]["FixtureThird"] == "fixture/third:1"
    payload = {"description": plan["description"], "plan_id": plan["session_id"], "targets": names,
               "campaign": {"sweep": plan["sweep"]}, "options": {"do_atc": True, "do_funcsim": True}}

    collected = {}

    async def probe(manager, soc, image):
        return {"ok": True, "image": image, "image_id": "sha256:" + str(names.index(soc)) * 64}

    async def submit(prompt, campaign, options):
        collected[campaign["target"]] = options
        return campaign["target"]

    monkeypatch.setattr(harness, "probe_backend", probe)
    monkeypatch.setattr(manager, "submit_harness", submit)
    assert (await client.post("/api/harness/run", json={**payload, "targets": names[:2]})).status_code == 422
    assert not collected
    accepted = await client.post("/api/harness/run", json=payload)
    assert accepted.status_code == 202, accepted.text
    assert list(accepted.json()["jobs"]) == names
    assert len({opts["harness_pair"] for opts in collected.values()}) == 1
    assert collected["FixtureThird"]["docker_image"] == "fixture/third:1"


@pytest.mark.asyncio
async def test_revise_keeps_parent_and_prior_cases(api):
    client, manager, _ = api
    parent = await submit(client, manager, "Conv 原任务")
    old = await manager.job_snapshot(parent)
    response = await client.post(f"/api/jobs/{parent}/revise", json={"prompt": "增加一个非方形输入"})
    assert response.status_code == 202, response.text
    child = response.json()["job_id"]
    await asyncio.wait_for(manager._tasks[child], 30)
    new = await manager.job_snapshot(child)
    assert new["options"]["parent_job_id"] == parent and "非方形输入" in new["prompt"]
    assert (await manager.job_snapshot(parent))["cases"] == old["cases"]


@pytest.mark.asyncio
async def test_revise_keeps_selected_platform_profile(api, monkeypatch):
    from app.tools import mindcmd_adapter

    client, manager, _ = api
    requested_images = []

    async def resolve_image(image):
        requested_images.append(image)
        return "sha256:" + "1" * 64

    async def compile_fixture(_, job, __):
        return {"image": job.options["docker_image"]}

    monkeypatch.setattr(mindcmd_adapter, "resolve_image", resolve_image)
    manager.register_stage("atc_compile", compile_fixture)
    response = await client.post("/api/jobs", json={"prompt": "平台继承回归", "options": {
        **CPU_OPTIONS, "do_atc": True, "soc": "Hi3519DV500", "use_platform_profile": True,
    }})
    assert response.status_code == 200
    parent = response.json()["job_id"]
    await asyncio.wait_for(manager._tasks[parent], 20)
    desired = config.load_settings()["npu"]["profiles"]["Hi3519DV500"]["image"]
    updated = "fixture/19dv500:updated"
    config.save_settings({"npu": {"profiles": {"Hi3519DV500": {"image": updated}}}})
    response = await client.post(f"/api/jobs/{parent}/revise", json={"prompt": "增加一个输入端点"})
    assert response.status_code == 202
    child = response.json()["job_id"]
    await asyncio.wait_for(manager._tasks[child], 20)
    snapshot = (await client.get(f"/api/jobs/{child}")).json()
    assert requested_images == [desired, updated]
    assert snapshot["options"]["strict_soc"] and snapshot["options"]["docker_image"] == updated
    assert manager.jobs[parent].options["docker_image"] == desired


@pytest.mark.asyncio
async def test_planning_failure_reason_survives_reload(api, monkeypatch):
    from app.stages import plan

    client, manager, store = api

    async def unavailable(*_):
        raise RuntimeError("规划服务暂不可用")

    monkeypatch.setattr(plan, "run_plan", unavailable)
    job_id = await submit(client, manager, "规划故障回归")
    await store._write_q.join()
    await asyncio.gather(*manager._db_writes)
    snapshot = (await client.get(f"/api/jobs/{job_id}")).json()
    assert snapshot["status"] == "failed"
    assert snapshot["execution_error"] == "规划服务暂不可用"
    restored = runner.JobManager(store, RegressionLLM(), None)
    await restored.recover_on_startup()
    assert (await restored.job_snapshot(job_id))["execution_error"] == "规划服务暂不可用"

@pytest.mark.asyncio
async def test_capability_matrix_separates_recipe_and_immutable_image(api, monkeypatch):
    from app.harness import probe
    from app import config
    import json

    client, manager, _ = api
    tags = {"test:main": "sha256:111111", "test:wrong": "sha256:222222"}
    calls = []

    async def resolve(label):
        return tags[label]

    class Tool:
        async def compile_and_sim(self, model, input_bins, out_dir, *, soc, image):
            calls.append((image, tuple(item.name for item in input_bins)))
            await asyncio.sleep(.035)
            out_dir.mkdir()
            observed = "Hi3516CV610" if image == "sha256:222222" else soc
            (out_dir / "oneclick.log").write_text(
                f"MGV_MINDCMD_VERSION MindCmd version: 3.0\n"
                f"[exec_command] /usr/local/Ascend/ascend-toolkit/6.10/bin/atc/bin/atc --soc_version={observed}\n")
            dumps = []
            for item in (model.parent / "golden").glob("*.npy"):
                dump = out_dir / (item.stem + ".0.1.bin")
                np.load(item, allow_pickle=False).astype(np.float32).tofile(dump)
                dumps.append(str(dump))
            return {"sim_dumps": dumps}

    monkeypatch.setattr(probe, "resolve_image", resolve)
    manager.tool = Tool()
    base = {"target": "Hi3519DV500", "image": "test:main", "recipes": ["conv", "dual_input_sub", "conv"]}
    route = "/api/harness/capabilities"
    older_data = {"Hi3519DV500": {"image": "test:main", "image_id": tags["test:main"], "ok": True,
                                  "requested_soc": "Hi3519DV500", "tested_at": "old"}}
    (config.DATA_DIR / "toolchain-probes.json").write_text(json.dumps(older_data))
    first, second = await asyncio.gather(client.post(route, json=base), client.post(route, json=base))
    assert len(calls) == 2 and ("sha256:111111", ("Z.bin", "A.bin")) in calls
    assert {row["recipe"] for row in first.json()["results"]} == {"conv", "dual_input_sub"}
    assert all(row["ok"] for row in second.json()["results"])
    wrong = (await client.post(route, json={**base, "image": "test:wrong", "recipes": ["conv"]})).json()["results"][0]
    assert wrong["failure"] == "target_mismatch"
    assert (await client.post(route, json=base)).json()["results"][0]["cached"]
    assert len(calls) == 3
    assert (await probe.baseline_evidence("Hi3519DV500", "test:main"))["atc_toolkits"] == ["6.10"]
    tags["test:main"] = "sha256:333333"
    assert await probe.baseline_evidence("Hi3519DV500", "test:main") == {}
    assert not (await client.post(route, json={**base, "recipes": ["conv"]})).json()["results"][0].get("cached")
    records = (await client.get(route)).json()["records"]
    assert len(records) == 4 and len(calls) == 4
    fresh = await client.post(route, json={**base, "recipes": ["conv"], "refresh": True})
    assert not fresh.json()["results"][0].get("cached") and len(calls) == 5
    assert len((await client.get(route)).json()["records"]) == 4
    extra = await client.post(route, json={**base, "recipes": ["asymmetric_conv", "maxpool"]})
    assert extra.status_code == 200, extra.text
    results = extra.json()["results"]
    assert [row["recipe"] for row in results] == ["asymmetric_conv", "maxpool"]
    assert all(row["ok"] and row["image_id"] == tags["test:main"] for row in results)
    assert [row["fixture"]["nodes"][0]["op_type"] for row in results] == ["Conv", "MaxPool"]
    assert all(row["fixture"]["outputs"][0]["dtype"] == "float32" for row in results)
    assert len((await client.get(route)).json()["records"]) == 6
