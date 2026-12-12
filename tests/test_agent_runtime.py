"""Contract, CLI and per-batch routing regression checks."""
import json
from types import SimpleNamespace

import pytest

from app.harness.agents import _admission
from app.harness.runtime import CommandClient, runtime
from app.llm.client import LLMError
from app.verify import report


@pytest.mark.parametrize("group", [2, 4])
def test_conv_chain_admission(group):
    spec = {"opset": 13, "inputs": [{"name": "x", "shape": [1,8,24,32], "dtype": "FLOAT"}],
            "outputs": [{"name": "out", "shape": [1,8,12,16], "dtype": "FLOAT"}],
            "initializers": [{"name": "w", "shape": [group,8//group,3,3], "dtype": "FLOAT"}],
            "nodes": [{"op": "Conv", "inputs": ["x","w"], "outputs": ["mid"],
                       "attrs": {"group": group, "strides": [2,2], "pads": [1,1,1,1]}},
                      {"op": "Relu", "inputs": ["mid"], "outputs": ["out"], "attrs": {}}]}
    with pytest.raises(ValueError, match="推导形状"):
        _admission(spec)
    spec["initializers"][0]["shape"][0] = 8
    _admission(spec)


@pytest.mark.asyncio
@pytest.mark.parametrize("backend", ["opencode", "claude"])
async def test_cli_protocol(tmp_path, monkeypatch, backend):
    cli = tmp_path / "fake"
    cli.write_text("""#!/usr/bin/env python3
import sys,json
assert 'user' in sys.stdin.read()
if 'run' in sys.argv:
    assert '--pure' in sys.argv
    print(json.dumps({'type':'text','part':{'text':'{}'}}))
else:
    assert '--tools' in sys.argv and '--strict-mcp-config' in sys.argv
    print(json.dumps({'result':'{}'}))
""")
    cli.chmod(0o700)
    monkeypatch.setenv("MGV_" + backend.upper() + "_BIN", str(cli))
    monkeypatch.setenv("MGV_OPENCODE_MODEL", "fake/model")
    job = SimpleNamespace(options=dict(mode="full_auto", agent_backend=backend))
    client = runtime(SimpleNamespace(llm=None), job)
    events = []
    assert await client.chat([{"role":"user","content":"test"}], on_delta=lambda *e: events.append(e)) == "{}"
    assert events == [("answer", "{}")]
    cli.write_text("#!/bin/sh\necho invalid")
    with pytest.raises(LLMError):
        await client.chat([])


def test_cli_does_not_accept_incomplete_pipeline():
    record = dict(job_id="j", status="completed", cases=[])
    assert not report(record)["verified"]
    stages = {s: {"status": "passed"} for s in ("onnx_build","golden","atc_compile","funcsim","compare")}
    record["cases"].append({"status":"passed","stages":stages})
    assert report(record)["verified"]
    del stages["funcsim"]
    assert not report(record)["verified"]


def test_explicit_batch_constraints():
    from app.harness.batch import batch_policy, check_batch
    text = "每批仅一个用例，第 1 批只测 group=2，第 2 批只测 group=4。"
    item = {"contract": {"nodes": [{"op": "Conv", "attrs": {"group": 2}}]}}
    check_batch([item], *batch_policy(text, 1))
    with pytest.raises(ValueError, match="group=4"):
        check_batch([item], *batch_policy(text, 2))
    with pytest.raises(ValueError, match="实际给出"):
        check_batch([item, item], *batch_policy(text, 1))
