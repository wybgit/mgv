import pytest
from harness.analysis import analyze, redact, validate_analysis


def test_bug_claim_requires_real_cited_line(tmp_path):
    (tmp_path / "atc.log").write_text("loading\nASSERT graph != nullptr\n", encoding="utf-8")
    config = {"mode": "llm"}
    def fake(*args):
        return {"category": "tool_crash", "bug_assessment": "suspected", "confidence": .8, "summary": "assertion observed", "evidence": [{"file": "atc.log", "line": 2, "excerpt": "ASSERT graph != nullptr"}], "hypotheses": [], "next_actions": ["reproduce"]}
    assert analyze(config, {"status": "completed"}, tmp_path, fake)["bug_assessment"] == "suspected"
    (tmp_path / "atc.log").write_text("normal conversion\n", encoding="utf-8")
    result = analyze(config, {}, tmp_path, fake)
    assert result["bug_assessment"] == "inconclusive"
    assert "analysis_error" in result


def test_analysis_failure_does_not_change_execution_result(tmp_path):
    task = {"status": "completed", "results": [{"status": "conversion_passed"}]}
    def unavailable(*args): raise TimeoutError("endpoint unavailable")
    result = analyze({"mode": "llm"}, task, tmp_path, unavailable)
    assert result["bug_assessment"] == "inconclusive"
    assert task["results"][0]["status"] == "conversion_passed"


def test_credentials_are_redacted(monkeypatch):
    monkeypatch.setenv("INTERN_API_KEY", "test-private-credential")
    assert "test-private-credential" not in redact("key test-private-credential")
    assert "sk-example-secret" not in redact("token sk-example-secret")
