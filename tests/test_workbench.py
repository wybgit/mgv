import copy
import io
import json
import urllib.error
import pytest
from harness.service import Service, llm
from harness.storage import Store
from harness.workbench import build_manifest, generate_report, reports, sha, coverage_facts
from harness.web import create_app


def test_report_snapshot_preserves_old_requirements_and_artifact_hash(tmp_path):
    service = Service(Store(tmp_path))
    p = service.create("覆盖")
    pid = p["id"]
    root = tmp_path / "projects" / pid
    artifact = root / "tasks/t1/atc.log"
    artifact.parent.mkdir(parents=True)
    artifact.write_text("compiled", encoding="utf-8")
    service.store.update(pid, lambda p: p.update(batches=[{"id": "b1", "request": "first", "config": {"tools": [{"id": "atc", "image_id": "sha256:fixed"}]}}], tasks=[{"id": "t1", "batch_id": "b1", "status": "completed", "results": [{"status": "conversion_passed", "accuracy": "not_run"}]}]))
    first = service.make_report(pid, service.config())
    old_bytes = (root / first["manifest_file"]).read_bytes()
    artifact.write_text("changed", encoding="utf-8")
    service.store.update(pid, lambda p: p["batches"].append({"id": "b2", "request": "second"}))
    second = service.make_report(pid, service.config())
    assert first["version"] == 1 and second["version"] == 2
    assert (root / first["manifest_file"]).read_bytes() == old_bytes
    manifest = json.loads(old_bytes)
    assert sha(manifest) == first["manifest_sha256"]
    assert manifest["batches"][0]["request"] == "first" and len(manifest["batches"]) == 1
    assert first["coverage"][0]["status"] == "covered"
    markdown = (root / "reports" / first["report_id"] / "report.md").read_text(encoding="utf-8")
    assert "覆盖报告 v1" in markdown and first["manifest_sha256"] in markdown
    assert "仿真与精度未执行" in markdown
    assert second["requirements"][-1]["status"] == "unknown"
    service.pool.shutdown(wait=True)


def test_partial_report_and_llm_failure_do_not_claim_coverage(tmp_path):
    service = Service(Store(tmp_path))
    pid = service.create("partial")["id"]
    service.store.update(pid, lambda p: p["tasks"].append({"id": "t1", "batch_id": "b1", "status": "planned", "results": []}))
    config = service.config()
    config["mode"] = "llm"
    def bad(*args):
        return {"summary": "覆盖完成", "coverage": [{"task_id": "t1", "status": "covered", "evidence": []}]}
    report = generate_report(service, pid, config, bad)
    assert report["partial"] is True
    assert report["coverage"][0]["status"] == "unexecuted"
    assert report["analysis"]["source"] == "deterministic" and "error" in report["analysis"]
    assert service.get(pid)["tasks"][0]["status"] == "planned"
    service.pool.shutdown(wait=True)


def test_real_llm_transport_records_failure_and_redacts(tmp_path, monkeypatch):
    service = Service(Store(tmp_path))
    pid = service.create("call")["id"]
    folder = tmp_path / "projects" / pid / "batches" / "b1"
    config = service.config()
    monkeypatch.setenv("INTERN_API_KEY", "test-private-value")
    def failing(*args, **kwargs):
        raise urllib.error.URLError("test-private-value")
    monkeypatch.setattr("urllib.request.urlopen", failing)
    with pytest.raises(urllib.error.URLError):
        llm(config, "prompt test-private-value", {"request": "test-private-value"}, folder, "plan")
    row = json.loads(next((tmp_path / "projects" / pid / "calls").glob("*.json")).read_text(encoding="utf-8"))
    assert row["role"] == "Planner" and row["status"] == "failed"
    assert row["started_at"] and row["finished_at"] and row["reasoning_available"] is False
    assert "test-private-value" not in json.dumps(row)
    assert "test-private-value" not in (folder / "plan-request.json").read_text(encoding="utf-8")
    service.pool.shutdown(wait=True)


def test_workbench_api_origin_and_report_busy(tmp_path):
    app = create_app(tmp_path)
    client = app.test_client()
    pid = client.post("/api/projects", json={"title": "api"}).json["id"]
    service = app.extensions["harness"]
    service.store.update(pid, lambda p: p.update(report_busy=True))
    assert client.post(f"/api/projects/{pid}/reports", json={}).status_code == 400
    assert client.post(f"/api/projects/{pid}/generate", json={"request": "x", "rules": ["baseline"]}).status_code == 400
    assert client.post(f"/api/projects/{pid}/reports", json={}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert len(client.get(f"/api/projects/{pid}/deliverables").json["groups"]) == 5
    assert client.get(f"/api/projects/{pid}/calls").json == []
    service.pool.shutdown(wait=True)


def test_neutral_tool_results_do_not_become_compilation_failure():
    base = {"tasks": [{"id": "t1", "batch_id": "b1", "status": "completed", "results": [{"status": "not_configured"}]}], "evidence": [{"file": "tasks/t1/model.onnx"}]}
    assert coverage_facts(base)[0]["status"] == "unknown"
    base["tasks"][0]["results"].append({"status": "conversion_passed"})
    assert coverage_facts(base)[0]["status"] == "covered"
    assert coverage_facts(base)[0]["tool_results"][0]["status"] == "not_configured"


def test_upload_invalid_protobuf_is_clear_and_preserves_reference(tmp_path):
    app = create_app(tmp_path)
    client = app.test_client()
    pid = client.post('/api/projects', json={'title': 'upload'}) .json['id']
    service = app.extensions['harness']
    original = {'file': 'references/old.onnx', 'sha256': 'retained'}
    service.store.update(pid, lambda p: p.update(reference=original))
    response = client.post(f'/api/projects/{pid}/reference', data={'file': (io.BytesIO(b'not protobuf'), 'bad.onnx')}, content_type='multipart/form-data')
    assert response.status_code == 400
    assert response.json['error'] == 'ONNX无法解析或校验失败，原参考模型未改变'
    assert service.get(pid)['reference'] == original
    assert not list((tmp_path / 'projects' / pid / 'references').glob('*.onnx'))
    service.pool.shutdown(wait=True)


@pytest.mark.parametrize("fault", ["cross_task", "missing", "duplicate"])
def test_llm_report_rejects_wrong_task_evidence_or_incomplete_rows(tmp_path, fault):
    service = Service(Store(tmp_path))
    pid = service.create("binding")["id"]
    root = tmp_path / "projects" / pid
    for tid in ("t1", "t2"):
        file = root / "tasks" / tid / "atc.log"
        file.parent.mkdir(parents=True)
        file.write_text("compiled", encoding="utf-8")
    service.store.update(pid, lambda p: p.update(tasks=[{"id": tid, "batch_id": "b1", "status": "completed", "results": [{"status": "conversion_passed"}]} for tid in ("t1", "t2")]))
    rows = [{"task_id": tid, "status": "covered", "evidence": [f"tasks/{tid}/atc.log"]} for tid in ("t1", "t2")]
    if fault == "cross_task":
        rows[0]["evidence"] = ["tasks/t2/atc.log"]
    elif fault == "missing":
        rows.pop()
    else:
        rows.append(copy.deepcopy(rows[0]))
    config = service.config()
    config["mode"] = "llm"
    report = generate_report(service, pid, config, lambda *args: {"summary": "claim", "coverage": rows})
    assert report["analysis"]["source"] == "deterministic" and report["analysis"]["error"]
    assert len(report["coverage"]) == 2
    assert report["coverage"][0]["evidence"] == ["tasks/t1/atc.log"]
    service.pool.shutdown(wait=True)
