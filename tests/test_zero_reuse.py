import copy
import hashlib

import pytest

from harness.service import Service
from harness.storage import Store
from harness.workbench import reports
from harness.workflow import validate_design


@pytest.mark.parametrize("flag", [True, "false", 0, None])
def test_positive_design_rejects_conflicting_or_untyped_no_additional_flag(flag):
    content = {"objective": "new coverage", "count_rationale": "one new point", "scope": [],
               "constraints": [], "coverage_dimensions": [], "exclusions": [], "open_questions": [],
               "recommended_case_count": 1, "test_points": [{"point_id": "p1", "intent": "Relu",
               "variation": "baseline", "rationale": "new", "expected_evidence": ["conversion log"]}],
               "complete": True, "no_additional_cases": flag}
    with pytest.raises(ValueError, match="no_additional_cases"):
        validate_design(content)
    content["no_additional_cases"] = False
    content["existing_evidence"] = ["background reference"]
    assert validate_design(content)["recommended_case_count"] == 1


def submit(service, pid, **body):
    body.setdefault("request_id", str(len(service.get(pid).get("operations", []))))
    op = service.workflow.submit(pid, body)
    service.pool.submit(lambda: None).result(timeout=10)
    return next(row for row in service.get(pid)["operations"] if row["id"] == op["id"])


def setup(service):
    pid = service.create("reuse")['id']
    design = submit(service, pid, action="design", request="Relu", mode="design")["result"]["design_id"]
    tid = submit(service, pid, action="cases", design_id=design)["result"]["task_ids"][0]
    rid = submit(service, pid, action="requirement", request="重复Relu测试需求")["result"]["requirement_id"]
    service.store.update(pid, lambda p: p.update(bindings={"workspace_id": "w", "session_id": "s"}))
    content = {**copy.deepcopy(service.get(pid)["designs"][0]), "recommended_case_count": 0,
               "test_points": [], "no_additional_cases": True, "count_rationale": "复用已有用例，不代表已执行"}
    return pid, tid, rid, content


def import_zero(service, pid, rid, content):
    return submit(service, pid, action="import_design", requirement_id=rid, content=content,
                  source={"workspace_id": "w", "session_id": "s"})


@pytest.mark.parametrize("bad_reference", ["task:" + "f" * 32, "../outside.log", "tasks/../../outside.log", "other-campaign/task.log"])
def test_zero_design_rejects_unknown_or_escaped_references_without_new_artifacts(tmp_path, bad_reference):
    service = Service(Store(tmp_path))
    try:
        pid, tid, rid, content = setup(service)
        before = copy.deepcopy(service.get(pid))
        case_path = tmp_path / "projects" / pid / "cases" / (tid + ".json")
        original = case_path.read_bytes()
        op = import_zero(service, pid, rid, {**content, "existing_evidence": [bad_reference]})
        assert op["status"] == "failed"
        assert service.get(pid)["designs"] == before["designs"]
        assert service.get(pid)["tasks"] == before["tasks"]
        assert case_path.read_bytes() == original
    finally:
        service.pool.shutdown()


def test_zero_design_cannot_use_other_campaign_case_or_non_array_evidence(tmp_path):
    service = Service(Store(tmp_path))
    try:
        pid, tid, rid, content = setup(service)
        foreign, foreign_tid, _, _ = setup(service)
        op = import_zero(service, pid, rid, {**content, "existing_evidence": ["task:" + foreign_tid]})
        assert op["status"] == "failed" and len(service.get(pid)["designs"]) == 1
        for invalid in ("task:" + tid, {"task": tid}, [None]):
            with pytest.raises(ValueError, match="字符串数组"):
                service.workflow.submit(pid, {"action": "import_design", "request_id": "invalid-" + str(type(invalid)),
                                              "requirement_id": rid, "content": {**content, "existing_evidence": invalid},
                                              "source": {"workspace_id": "w", "session_id": "s"}})
        assert service.get(foreign)["tasks"][0]["id"] == foreign_tid
    finally:
        service.pool.shutdown()


@pytest.mark.parametrize("state,expected", [("planned", "unexecuted"), ("failed", "failed")])
def test_real_zero_reuse_snapshots_and_links_existing_state_without_provider_or_tool(tmp_path, monkeypatch, state, expected):
    service = Service(Store(tmp_path))
    try:
        pid, tid, rid, content = setup(service)
        if state == "failed":
            service.task_update(pid, tid, status="completed", results=[{"tool": "atc", "status": "conversion_rejected", "accuracy": "not_run"}])
        artifact = tmp_path / "projects" / pid / "tasks" / tid / "saved.log"
        artifact.parent.mkdir(parents=True)
        artifact.write_bytes(b"original evidence\n")
        original_case = (tmp_path / "projects" / pid / "cases" / (tid + ".json")).read_bytes()
        original_task = copy.deepcopy(service.get(pid)["tasks"][0])
        monkeypatch.setattr("harness.service.llm", lambda *a, **k: pytest.fail("zero reuse called provider"))
        monkeypatch.setattr("harness.service.run_tool", lambda *a, **k: pytest.fail("zero reuse ran tool"))
        op = import_zero(service, pid, rid, {**content, "existing_evidence": ["task:" + tid, f"tasks/{tid}/saved.log"]})
        assert op["status"] == "completed"
        did = op["result"]["design_id"]
        design = service.get(pid)["designs"][-1]
        assert design["evidence_refs"][0]["task_id"] == tid
        assert design["evidence_refs"][1]["sha256"] == hashlib.sha256(artifact.read_bytes()).hexdigest()
        completed = submit(service, pid, action="cases", design_id=did, mode="auto")
        assert completed["status"] == "completed" and completed["result"]["task_ids"] == []
        assert service.get(pid)["tasks"] == [original_task]
        assert (tmp_path / "projects" / pid / "cases" / (tid + ".json")).read_bytes() == original_case
        assert artifact.read_bytes() == b"original evidence\n"
        report = reports(tmp_path / "projects" / pid)[-1]
        reused = next(row for row in report["requirements"] if row["revision_id"] == design["batch_id"])
        assert reused["task_ids"] == [tid]
        assert report["coverage"][0]["status"] == expected
        assert report["partial"] is (state == "planned")
    finally:
        service.pool.shutdown()


def test_zero_reuse_rejects_missing_file_and_symlink(tmp_path):
    service = Service(Store(tmp_path))
    try:
        pid, tid, rid, content = setup(service)
        folder = tmp_path / "projects" / pid / "tasks" / tid
        folder.mkdir(parents=True)
        for name in ("missing.log", "linked.log"):
            if name == "linked.log":
                outside = tmp_path / "outside.log"
                outside.write_bytes(b"must not read")
                (folder / name).symlink_to(outside)
            result = import_zero(service, pid, rid, {**content, "existing_evidence": [f"tasks/{tid}/{name}"]})
            assert result["status"] == "failed" and len(service.get(pid)["designs"]) == 1
    finally:
        service.pool.shutdown()


@pytest.mark.parametrize("legacy_fingerprint", [False, True])
def test_generated_case_reuses_edited_exact_case_without_rewriting_history(tmp_path, legacy_fingerprint):
    service = Service(Store(tmp_path))
    try:
        pid, tid, _, _ = setup(service)
        edited = submit(service, pid, action="revise_case", task_id=tid, base_version=1,
                        patch={"spec": "Relu [1,3,8,8] shape"})["result"]["task_id"]
        if legacy_fingerprint:
            # Historical edits used a different digest. Reading them must not
            # require an in-place migration of either the task or its artifact.
            service.store.update(pid, lambda p: next(t for t in p["tasks"] if t["id"] == edited).update(fingerprint="historical-whole-case-digest"))
        before = copy.deepcopy(service.get(pid)["tasks"])
        path = tmp_path / "projects" / pid / "cases" / (edited + ".json")
        original = path.read_bytes()
        did = submit(service, pid, action="design", request="形状规则", rules=["shape"], mode="design")["result"]["design_id"]
        result = submit(service, pid, action="cases", design_id=did)
        assert result["status"] == "completed"
        assert result["result"]["duplicates"] == 1 and result["result"]["task_ids"] == []
        assert service.get(pid)["tasks"] == before and path.read_bytes() == original
        link = service.get(pid)["case_links"][-1]
        assert link["design_id"] == did and link["task_id"] == edited and link["relation"] == "existing"
    finally:
        service.pool.shutdown()
