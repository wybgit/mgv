from harness.models import demo_ir
from harness.service import Service
from harness.storage import Store


def setup_service(tmp_path, monkeypatch, planned=None):
    calls = {"generate": 0, "tool": 0}
    specs = planned or [{"title": "Relu", "intent": "validate relu", "spec": "Relu [1,3,8,8]", "rule": "baseline"}]
    def fake_llm(config, system, payload, folder, tag):
        if tag == "design":
            return {"objective":"test", "scope":[], "constraints":[], "coverage_dimensions":[], "test_points":[{"point_id":"p1","intent":"test","variation":"shape","rationale":"test","expected_evidence":["log"]}],"exclusions":[],"open_questions":[],"recommended_case_count":len(specs),"count_rationale":"one per spec","complete":True}
        if tag == "cases":
            return {"complete":True,"cases":[{**s,"point_ids":["p1"],"operators":["Relu"],"model_spec":{"opset":13,"nodes":[{"op_type":"Relu"}],"inputs":[{"name":"x","shape":[1,3,8,8],"dtype":"float32"}],"outputs":[{"name":"y","shape":[1,3,8,8],"dtype":"float32"}]},"preconditions":[],"input_strategy":"seed","expected_checks":[],"bug_signals":[],"limitations":[]} for s in specs]}
        if tag == "generate":
            calls["generate"] += 1
            return demo_ir("baseline")
        if tag == "intent-review": return {"matches": True, "issues": []}
        if tag == "analysis":
            return {"category": "conversion", "summary": "no root cause confirmed", "bug_assessment": "inconclusive", "confidence": 0, "evidence": [], "hypotheses": [], "next_actions": []}
        raise AssertionError(tag)
    def fake_tool(tool, *args):
        calls["tool"] += 1
        return {"tool": tool["id"], "status": "conversion_rejected", "accuracy": "not_run", "threshold_snapshot": tool["threshold"]}
    monkeypatch.setattr("harness.service.llm", fake_llm)
    monkeypatch.setattr("harness.service.run_tool", fake_tool)
    service = Service(Store(tmp_path))
    config = service.config()
    config["mode"] = "llm"
    config["llm"].update(base_url="https://example.test/v1", model="test")
    config["tools"] = [{"id": "test-atc", "kind": "docker_atc", "enabled": True, "threshold": .95}]
    service.store.write("settings.json", config)
    return service, calls


def drain(service):
    service.pool.submit(lambda: None).result(timeout=10)


def test_plan_only_then_execute_uses_config_snapshot(tmp_path, monkeypatch):
    service, calls = setup_service(tmp_path, monkeypatch)
    try:
        p = service.create("campaign")
        service.generate(p["id"], "Relu", ["baseline"], 1, True)
        drain(service)
        assert calls["generate"] == 0 and calls["tool"] == 0
        assert service.get(p["id"])["tasks"][0]["status"] == "planned"
        task_id = service.get(p["id"])["tasks"][0]["id"]
        campaign_root = tmp_path / "projects" / p["id"]
        assert (campaign_root / "cases" / f"{task_id}.json").is_file()
        assert len(list((campaign_root / "designs").glob("*.json"))) == 1
        assert not list(campaign_root.rglob("*.onnx"))
        changed = service.config()
        changed["tools"][0]["threshold"] = .5
        service.store.write("settings.json", changed)
        assert service.start(p["id"]) == 1
        drain(service)
        task = service.get(p["id"])["tasks"][0]
        assert task["results"][0]["threshold_snapshot"] == .95
        assert task["analysis"]["source"] == "llm"
    finally:
        service.pool.shutdown(wait=True)


def test_valid_model_tool_failure_never_regenerates(tmp_path, monkeypatch):
    service, calls = setup_service(tmp_path, monkeypatch)
    try:
        p = service.create("campaign")
        service.generate(p["id"], "Relu", ["baseline"], 1, False)
        drain(service)
        task = service.get(p["id"])["tasks"][0]
        assert calls == {"generate": 1, "tool": 1}
        assert task["status"] == "completed"
        assert task["results"][0]["status"] == "conversion_rejected"
        assert len(task["attempts"]) == 1
        assert task["analysis"]["bug_assessment"] == "inconclusive"
    finally:
        service.pool.shutdown(wait=True)


def test_append_batch_preserves_old_task_and_skips_exact_duplicate(tmp_path, monkeypatch):
    specs = [{"title": "Relu", "intent": "test", "spec": "Relu [1,3,8,8]", "rule": "baseline"}]
    service, calls = setup_service(tmp_path, monkeypatch, specs)
    try:
        p = service.create("campaign")
        service.generate(p["id"], "first", ["baseline"], 1, False)
        drain(service)
        old = service.get(p["id"])["tasks"][0]
        specs.append({"title": "Relu boundary", "intent": "new boundary", "spec": "Relu [1,3,1,1]", "rule": "shape"})
        service.generate(p["id"], "add shape boundary", ["shape"], 2, True)
        drain(service)
        current = service.get(p["id"])
        assert len(current["batches"]) == 2 and len(current["tasks"]) == 2
        assert current["tasks"][0] == old
        assert current["batches"][-1]["duplicates"] == 1
        assert current["tasks"][-1]["status"] == "planned"
    finally:
        service.pool.shutdown(wait=True)
