import copy
from concurrent.futures import ThreadPoolExecutor

from harness.service import Service
from harness.storage import Store


def submit(service, pid, **body):
    body.setdefault("request_id", str(len(service.get(pid).get("operations", []))))
    op = service.workflow.submit(pid, body)
    service.pool.submit(lambda: None).result(timeout=10)
    return next(row for row in service.get(pid)["operations"] if row["id"] == op["id"])


def case(point):
    return {"title": point, "intent": "Relu", "spec": "Relu " + point, "rule": "baseline",
            "point_ids": [point], "operators": ["Relu"], "preconditions": [],
            "model_spec": {"opset": 13, "nodes": [{"op_type": "Relu"}],
                           "inputs": [{"name": "x", "shape": [1, 2], "dtype": "float32"}],
                           "outputs": [{"name": "y", "shape": [1, 2], "dtype": "float32"}]},
            "input_strategy": "seed42", "expected_checks": ["合法性"], "bug_signals": [], "limitations": []}


def test_continuation_is_one_child_per_source_even_for_concurrent_repeated_clicks(tmp_path, monkeypatch):
    service = Service(Store(tmp_path))
    try:
        pid = service.create("continuation identity")["id"]
        did = submit(service, pid, action="design", request="Relu", rules=["baseline", "shape"], mode="design")["result"]["design_id"]
        config = service.config()
        config["mode"] = "llm"
        service.store.write("settings.json", config)
        service.store.update(pid, lambda p: p["batches"][0].update(config=copy.deepcopy(config)))
        calls = []
        def provider(*args):
            calls.append(1)
            return {"cases": [case("p1")], "complete": False} if len(calls) == 1 else {"cases": [case("p2")], "complete": len(calls) > 2}
        monkeypatch.setattr("harness.service.llm", provider)
        source = submit(service, pid, action="cases", design_id=did)
        assert source["status"] == "needs_continuation"
        original_partial = copy.deepcopy(source["partial_output"])
        first_body = {"action": "continue", "operation_id": source["id"], "request_id": "resume-first"}
        with ThreadPoolExecutor(max_workers=2) as clients:
            a = clients.submit(service.workflow.submit, pid, first_body)
            b = clients.submit(service.workflow.submit, pid, {**first_body, "request_id": "resume-other-click"})
            first, repeated = a.result(), b.result()
        service.pool.submit(lambda: None).result(timeout=10)
        assert first["id"] == repeated["id"] and len(calls) == 2
        first = next(row for row in service.get(pid)["operations"] if row["id"] == first["id"])
        assert first["status"] == "needs_continuation" and first["resumed_from"] == source["id"]
        final = submit(service, pid, action="continue", operation_id=first["id"], request_id="resume-final")
        assert final["status"] == "completed" and len(calls) == 3
        before = copy.deepcopy(service.get(pid))
        assert service.workflow.submit(pid, first_body)["id"] == first["id"]
        assert service.workflow.submit(pid, {"action": "continue", "operation_id": first["id"], "request_id": "resume-final"})["id"] == final["id"]
        assert service.workflow.submit(pid, {"action": "continue", "operation_id": first["id"], "request_id": "yet-another-click"})["id"] == final["id"]
        assert service.get(pid) == before and len(calls) == 3
        saved_source = next(row for row in before["operations"] if row["id"] == source["id"])
        assert saved_source["status"] == "needs_continuation" and saved_source["partial_output"] == original_partial
        assert saved_source["continued_by"] == first["id"]
        assert len(before["tasks"]) == 2
    finally:
        service.pool.shutdown()
