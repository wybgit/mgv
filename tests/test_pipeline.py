from harness.pipeline import Pipeline, Stage


def test_failure_skips_dependents_but_runs_independent_and_analysis(tmp_path):
    visited = []
    def fail(ctx):
        visited.append("atc")
        raise RuntimeError("compiler assertion")
    def mark(name):
        return lambda ctx: visited.append(name)
    result = Pipeline([Stage("atc", fail), Stage("simulation", mark("simulation"), ("atc",)), Stage("other_tool", mark("other")), Stage("analysis", mark("analysis"), ("atc", "simulation"), always=True)]).run({"folder": tmp_path})
    assert visited == ["atc", "other", "analysis"]
    assert [r["status"] for r in result] == ["failed", "skipped", "passed", "passed"]
    assert (tmp_path / "pipeline-atc.log").exists()
