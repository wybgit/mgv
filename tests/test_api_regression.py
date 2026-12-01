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
from app.api import artifacts, events, graph, jobs, settings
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
