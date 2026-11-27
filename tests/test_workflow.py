import copy
import io
import json
import pytest
from harness.web import create_app
from harness.service import Service, _llm
from harness.storage import Store
from harness.llm_stream import decode_sse, ProviderOutputError, append_event
from harness.prompt_registry import operator_names, shape_feedback


def wait(service):
    service.pool.submit(lambda: None).result(timeout=10)


def submit(service, pid, **body):
    body.setdefault("request_id", str(len(service.get(pid).get("operations", []))))
    op = service.workflow.submit(pid, body)
    wait(service)
    return next(o for o in service.get(pid)["operations"] if o["id"] == op["id"])


def designed(service, pid):
    op = submit(service, pid, action="design", request="Relu", rules=["baseline", "shape"], mode="design")
    assert op["status"] == "completed"
    return op["result"]["design_id"]


def test_explicit_stages_isolate_cases_models_runs_and_analyses(tmp_path, monkeypatch):
    service = Service(Store(tmp_path))
    tool_calls = []
    def tool_run(tool, *args):
        tool_calls.append(tool["id"])
        return {"tool":tool["id"], "status":"conversion_rejected", "accuracy":"not_run"}
    monkeypatch.setattr("harness.service.run_tool", tool_run)
    pid = service.create("stages")["id"]
    did = designed(service, pid)
    assert not service.get(pid)["tasks"]
    assert not list(tmp_path.rglob("*.onnx"))
    cases = submit(service, pid, action="cases", design_id=did)["result"]["task_ids"]
    assert len(cases) == 2
    submit(service, pid, action="model", task_id=cases[0])
    p = service.get(pid)
    a, b = p["tasks"]
    assert a["status"] == "model_ready" and len(a["model_versions"]) == 1
    assert not a["runs"] and not a["analyses"] and b["status"] == "planned"
    assert not tool_calls
    submit(service, pid, action="execute", task_id=cases[0])
    a = service.get(pid)["tasks"][0]
    assert len(a["runs"]) == 1 and len(a["attempts"]) == 1
    assert not a["analyses"] and len(tool_calls) == 1
    before = copy.deepcopy(a["runs"])
    submit(service, pid, action="analyze", task_id=cases[0])
    submit(service, pid, action="analyze", task_id=cases[0])
    a, b = service.get(pid)["tasks"]
    assert len(a["analyses"]) == 2 and a["runs"] == before and len(tool_calls) == 1
    assert b["attempts"] == [] and b["results"] == []
    with pytest.raises(ValueError, match="不会隐式生成或重复运行"):
        service.workflow.submit(pid, {"action":"execute", "task_id":cases[0], "request_id":"again"})
    with pytest.raises(ValueError, match="不会隐式生成或重复运行"):
        service.workflow.submit(pid, {"action":"execute", "task_id":cases[1], "request_id":"missing"})
    service.pool.shutdown()


def test_default_auto_uses_frozen_stages_and_preserves_legal_tool_failure(tmp_path, monkeypatch):
    service = Service(Store(tmp_path))
    calls = []
    monkeypatch.setattr("harness.service.run_tool", lambda tool,*args: calls.append(tool["id"]) or {"tool":tool["id"],"status":"conversion_rejected","accuracy":"not_run"})
    pid = service.create("auto")["id"]
    op = submit(service,pid,action="design",request="demo",rules=["baseline"])
    assert op["status"] == "completed"
    task = service.get(pid)["tasks"][0]
    assert len(task["attempts"]) == len(task["runs"]) == len(task["analyses"]) == 1
    assert calls == ["ort-smoke"] and task["results"][0]["accuracy"] == "not_run"
    assert task["status"] == "completed"
    service.pool.shutdown()


def test_edit_versions_conflicts_idempotency_and_stale_relations(tmp_path):
    service = Service(Store(tmp_path))
    pid = service.create("versions")["id"]
    did = designed(service,pid)
    cases = submit(service,pid,action="cases",design_id=did)["result"]["task_ids"]
    old_design = (tmp_path / "projects" / pid / "designs" / (did+".json")).read_bytes()
    body = {"action":"revise_design","design_id":did,"base_version":1,"patch":{"objective":"revised"},"request_id":"edit"}
    op = service.workflow.submit(pid,body)
    wait(service)
    again = service.workflow.submit(pid,body)
    assert again["id"] == op["id"]
    with pytest.raises(ValueError, match="request_id冲突"):
        service.workflow.submit(pid,{**body,"patch":{"objective":"different"}})
    with pytest.raises(ValueError, match="已被替代"):
        service.workflow.submit(pid,{**body,"request_id":"edit-stale"})
    assert (tmp_path / "projects" / pid / "designs" / (did+".json")).read_bytes() == old_design
    assert all(t["based_on_old_design"] for t in service.workflow.view(pid)["tasks"])
    submit(service,pid,action="model",task_id=cases[0])
    old = copy.deepcopy(service.get(pid)["tasks"][0])
    new = submit(service,pid,action="revise_case",task_id=cases[0],base_version=1,patch={"spec":"Relu [1,3,2,2]"})["result"]
    assert new["version"] == 2 and new["task_id"] != cases[0]
    assert service.get(pid)["tasks"][0] == old
    assert not service.get(pid)["tasks"][-1]["model_versions"]
    with pytest.raises(ValueError, match="已被替代"):
        service.workflow.submit(pid,{"action":"revise_case","task_id":cases[0],"request_id":"old","patch":{"spec":"x"}})
    service.pool.shutdown()


def test_legacy_projection_does_not_rewrite_history(tmp_path):
    service = Service(Store(tmp_path))
    pid = service.create("old")["id"]
    service.store.update(pid,lambda p:p["batches"].append({"id":"b1","request":"old", "status":"completed"}))
    path = tmp_path / "projects" / pid / "project.json"
    before = path.read_bytes()
    assert service.workflow.view(pid)["designs"][0]["legacy"] is True
    assert service.workflow.view(pid)["designs"][0]["test_points"] == []
    assert path.read_bytes() == before
    service.pool.shutdown()


def test_partial_design_continue_and_budget_never_commit_partial_cases(tmp_path, monkeypatch):
    service = Service(Store(tmp_path))
    pid = service.create("partial")["id"]
    did = designed(service,pid)
    full = service.get(pid)["designs"][0]
    config = service.config()
    config["mode"] = "llm"
    service.store.write("settings.json",config)
    seen = []
    def fake(config, system, payload, folder, tag):
        seen.append(payload)
        return {**full,"complete":False,"continuation":"remaining"} if len(seen)==1 else {**full,"complete":True}
    monkeypatch.setattr("harness.service.llm",fake)
    op = submit(service,pid,action="design",request="new",mode="design")
    assert op["status"] == "needs_continuation" and op["partial_output"]["continuation"] == "remaining"
    assert len(service.get(pid)["designs"]) == 1 and not service.get(pid)["tasks"]
    resumed = submit(service,pid,action="continue",operation_id=op["id"])
    assert resumed["status"] == "completed"
    assert seen[-1]["continuation"]["previous_output"]["complete"] is False
    assert len(service.get(pid)["requirements"]) == 2
    service.pool.shutdown()


def test_native_import_requires_binding_and_does_not_call_provider(tmp_path, monkeypatch):
    service = Service(Store(tmp_path))
    pid = service.create("native")["id"]
    did = designed(service,pid)
    content = service.get(pid)["designs"][0]
    rid = service.get(pid)["requirements"][0]["id"]
    body = {"action":"import_design","request_id":"native","requirement_id":rid,"content":content,"source":{"workspace_id":"w1","session_id":"s1"}}
    with pytest.raises(ValueError,match="绑定不匹配"):
        service.workflow.submit(pid,body)
    service.store.update(pid,lambda p:p.update(bindings={"workspace_id":"w1","session_id":"s1"}))
    monkeypatch.setattr("harness.service.llm",lambda *a:pytest.fail("native import called worker LLM"))
    op = submit(service,pid,**body)
    assert op["status"] == "completed" and not service.get(pid)["tasks"]
    design = service.get(pid)["designs"][-1]
    assert design["source"]["provider"] == "dsh"
    service.pool.shutdown()


def test_zero_new_cases_requires_evidence(tmp_path):
    from harness.workflow import validate_design, validate_cases
    service = Service(Store(tmp_path))
    pid=service.create("zero")["id"]
    designed(service,pid)
    value={**service.get(pid)["designs"][0],"test_points":[],"recommended_case_count":0,"no_additional_cases":True,"existing_evidence":["task:known"]}
    assert validate_design(value)["recommended_case_count"] == 0
    assert validate_cases({"cases":[],"complete":True},value) == []
    with pytest.raises(ValueError,match="零新增"):
        validate_design({**value,"existing_evidence":[]})
    service.pool.shutdown()


def sse(*items):
    return io.BytesIO("".join("data: "+(x if isinstance(x,str) else json.dumps(x))+"\n\n" for x in items).encode())


def test_provider_stream_chunks_precede_completion_and_interruption_is_invalid():
    received=[]
    response=sse({"choices":[{"delta":{"content":"{\"ok\":"}}]}, {"choices":[{"delta":{"content":"true}"},"finish_reason":"stop"}]},"[DONE]")
    raw,meta=decode_sse(response,"openai-completions",lambda kind,text:received.append((kind,text)))
    assert received==[("output_delta",'{"ok":'),("output_delta","true}")]
    assert json.loads(raw)=={"ok":True} and meta["finish_reason"]=="stop"
    with pytest.raises(ProviderOutputError,match="stream_interrupted"):
        decode_sse(sse({"choices":[{"delta":{"content":"partial"}}]}),"openai-completions",lambda *a:None)
    received=[]
    raw,meta=decode_sse(sse({"type":"message_start","message":{"model":"m"}}, {"type":"content_block_delta","delta":{"type":"text_delta","text":"{}"}}, {"type":"message_delta","delta":{"stop_reason":"end_turn"}},{"type":"message_stop"}),"anthropic-messages",lambda *x:received.append(x))
    assert raw=="{}" and received==[("output_delta","{}")] and meta["finish_reason"]=="end_turn"


def test_transport_redacts_split_key_and_rejects_truncation(tmp_path,monkeypatch):
    service=Service(Store(tmp_path))
    config=service.config()
    key="sk-"+"a"*45
    config["llm"]["api_key"]=key
    captured=[]
    config["_stream_event"]=lambda kind,**value:captured.append(value)
    class Response(io.BytesIO):
        headers={"Content-Type":"text/event-stream"}
    chunks=[{"choices":[{"delta":{"content":'{"text":"'+"b"*200+key[:24]}}]}, {"choices":[{"delta":{"content":key[24:]+'"}'},"finish_reason":"stop"}]},"[DONE]"]
    monkeypatch.setattr("urllib.request.urlopen",lambda *a,**k:Response(sse(*chunks).getvalue()))
    folder=tmp_path/"call"
    result=_llm(config,"system",{},folder,"generate")
    assert key not in json.dumps(result) and key not in json.dumps(captured)
    deltas = "".join(x.get("delta", "") for x in captured)
    assert key[:24] not in deltas and key[24:] not in deltas
    assert key not in "".join(p.read_text() for p in folder.glob("*"))
    monkeypatch.setattr("urllib.request.urlopen",lambda *a,**k:Response(sse({"choices":[{"delta":{"content":"{partial"},"finish_reason":"length"}]},"[DONE]").getvalue()))
    with pytest.raises(ProviderOutputError,match="response_truncated"):
        _llm(config,"system",{},tmp_path/"truncated","design")
    service.pool.shutdown()


def test_event_replay_and_origin_guard(tmp_path):
    app=create_app(tmp_path)
    client=app.test_client()
    pid=client.post("/api/projects",json={"title":"events"}).json["id"]
    root=tmp_path/"projects"/pid
    a=append_event(root,{"type":"output_delta","call_id":"c","delta":"first"})
    b=append_event(root,{"type":"output_delta","call_id":"c","delta":"second"})
    assert client.get(f"/api/projects/{pid}/stream?after={a['seq']}").json["events"]==[b]
    replay=client.get(f"/api/projects/{pid}/stream",headers={"Accept":"text/event-stream","Last-Event-ID":str(a['seq'])})
    assert "second" in replay.text and "first" not in replay.text
    assert client.post(f"/api/projects/{pid}/workflow/actions",json={"action":"design"},headers={"Origin":"https://evil.example"}).status_code==403
    assert client.get(f"/api/projects/{pid}/workflow").json["schema_version"]=="2.0"
    app.extensions["harness"].pool.shutdown()


def test_shape_feedback_and_schema_selection_never_mutate_ir():
    from harness.models import demo_ir
    task={"title":"Conv + ReLU", "spec":"kernel_size=5 stride2"}
    assert set(operator_names(task))=={"Conv","Relu"}
    ir={"Nodes":[{"Node_Name":"conv1","Op_Type":"Conv","Inputs":[{"Shape":[1,3,7,9]},{"Shape":[2,3,5,5]}],"Outputs":[{"Shape":[1,2,2,3]}],"Attributes":[{"Name":"strides","Value":[2,2]},{"Name":"pads","Value":[1,1,1,1]}]}]}
    old=copy.deepcopy(ir)
    assert shape_feedback(ir)[0]["expected"]==[1,2,3,4]
    assert ir==old


def test_model_repair_receives_previous_ir_and_shape_explanation(tmp_path,monkeypatch):
    service=Service(Store(tmp_path))
    pid=service.create("repair")["id"]
    did=designed(service,pid)
    tid=submit(service,pid,action="cases",design_id=did)["result"]["task_ids"][0]
    config=service.config()
    config["mode"]="llm"
    # Freeze the case environment as LLM; a model action must honor that snapshot.
    service.store.update(pid,lambda p:p["batches"][0].update(config=copy.deepcopy(config)))
    ir={"Case_Name":"conv","Case_Purpose":"shape","Framework":"onnx","Opset":13,"Seed":42,"Model_Inputs":["x"],"Model_Outputs":["y"],"Nodes":[{"Node_Name":"conv1","Op_Type":"Conv","Inputs":[{"Name":"x","Shape":[1,3,7,9],"Data_Type":"float32","Data_Format":"Online","Data_Range":[-1,1]},{"Name":"w","Shape":[2,3,5,5],"Data_Type":"float32","Data_Format":"Offline","Data_Range":[-1,1]}],"Outputs":[{"Name":"y","Shape":[1,2,2,3],"Data_Type":"float32"}],"Attributes":[{"Name":"strides","Type":"INTS","Value":[2,2]},{"Name":"pads","Type":"INTS","Value":[1,1,1,1]}]}]}
    calls=[]
    def fake(conf,system,payload,folder,tag):
        if tag=="intent-review":
            return {"matches":True,"issues":[]}
        assert tag=="generate"
        calls.append(payload)
        answer=copy.deepcopy(ir)
        if len(calls)>1:
            answer["Nodes"][0]["Outputs"][0]["Shape"]=[1,2,3,4]
        return answer
    monkeypatch.setattr("harness.service.llm",fake)
    op=submit(service,pid,action="model",task_id=tid)
    assert op["status"]=="completed"
    task=service.get(pid)["tasks"][0]
    assert [a["status"] for a in task["attempts"]]==["invalid","valid"]
    assert task["attempts"][0]["error_code"]=="shape_error"
    assert calls[1]["previous_ir"]==ir
    assert calls[1]["shape_feedback"][0]["expected"]==[1,2,3,4]
    assert not task["runs"] and not task["analyses"]
    assert (tmp_path/"projects"/pid/"tasks"/tid/"attempt-0"/"ir.json").exists()
    service.pool.shutdown()


def test_admin_budget_keeps_full_plan_and_never_slices_cases(tmp_path):
    service=Service(Store(tmp_path))
    pid=service.create("budget")["id"]
    did=designed(service,pid)
    config=service.config()
    config["resource_budget"]={"case_count":1}
    service.store.write("settings.json",config)
    op=submit(service,pid,action="cases",design_id=did)
    assert op["status"]=="needs_continuation"
    assert len(op["partial_output"]["cases"])==2
    assert service.get(pid)["tasks"]==[]
    assert not list(tmp_path.rglob("*.onnx"))
    service.pool.shutdown()


def test_requirement_only_has_no_synthetic_design_or_cases(tmp_path):
    service=Service(Store(tmp_path))
    pid=service.create("requirement")["id"]
    submit(service,pid,action="requirement",request="natural requirement",rules=["baseline"])
    view=service.workflow.view(pid)
    assert len(view["requirements"])==1 and view["designs"]==[] and view["tasks"]==[]
    service.pool.shutdown()


def test_prompt_examples_are_real_opset13_models():
    import onnx
    from harness.prompt_registry import ROOT, template
    from harness.dsl import to_model
    examples=json.loads((ROOT/"model_examples.json").read_text())
    assert {x["Case_Name"] for x in examples}=={"single","cascade","branch"}
    for ir in examples:
        onnx.checker.check_model(to_model(ir),full_check=True)
    system,asset=template("model")
    assert "branch" in system and asset["sha256"]


def planning_case(point, name):
    return {"title":name,"intent":"验证Relu","spec":"Relu " + name,"rule":"baseline", "point_ids":[point],"operators":["Relu"],"preconditions":[],"model_spec":{"opset":13,"nodes":[{"op_type":"Relu"}],"inputs":[{"name":"x","shape":[1,2],"dtype":"float32"}],"outputs":[{"name":"y","shape":[1,2],"dtype":"float32"}]},"input_strategy":"seed42","expected_checks":["合法性"],"bug_signals":[],"limitations":[]}


@pytest.mark.parametrize("mode", ["cases", "auto"])
def test_nested_case_continuation_resumes_same_design_and_keeps_completed_points(tmp_path, monkeypatch, mode):
    service=Service(Store(tmp_path))
    pid=service.create("resume nested")["id"]
    designed(service,pid)
    design=copy.deepcopy(service.get(pid)["designs"][0])
    config=service.config()
    config["mode"]="llm"
    service.store.write("settings.json",config)
    calls=[]
    executions=[]
    def fake(conf, system, payload, folder, tag):
        calls.append((tag,copy.deepcopy(payload)))
        if tag=="design": return design
        assert tag=="cases"
        return {"cases":[planning_case("p1","first")],"complete":False,"continuation":"p2"} if len(calls)==2 else {"cases":[planning_case("p2","second")],"complete":True}
    monkeypatch.setattr("harness.service.llm",fake)
    monkeypatch.setattr(service,"execute",lambda pid,tid,conf:executions.append(tid))
    op=submit(service,pid,action="design",request="new requirement",mode=mode)
    assert op["status"]=="needs_continuation"
    did=service.get(pid)["designs"][-1]["id"]
    assert op["continuation"]["request"]["action"]=="cases"
    assert op["continuation"]["request"]["design_id"]==did
    assert not service.get(pid)["tasks"] and not executions
    resumed=submit(service,pid,action="continue",operation_id=op["id"])
    assert resumed["status"]=="completed"
    assert [tag for tag,_ in calls]==["design","cases","cases"]
    assert calls[-1][1]["continuation"]["previous_output"]["cases"][0]["point_ids"]==["p1"]
    assert len(service.get(pid)["designs"])==2
    tasks=service.get(pid)["tasks"]
    assert len(tasks)==2 and {t["design_id"] for t in tasks}=={did}
    assert len(executions)==(2 if mode=="auto" else 0)
    service.pool.shutdown()


def test_budget_resume_waits_for_adjustment_and_reuses_saved_complete_plan(tmp_path, monkeypatch):
    service=Service(Store(tmp_path))
    pid=service.create("budget resume")["id"]
    did=designed(service,pid)
    config=service.config()
    config["mode"]="llm"
    config["resource_budget"]={"case_count":1}
    service.store.write("settings.json",config)
    service.store.update(pid,lambda p:p["batches"][0].update(config=copy.deepcopy(config)))
    calls=[]
    def fake(*args):
        calls.append(1)
        if len(calls)>1: pytest.fail("budget continuation called provider again")
        return {"cases":[planning_case("p1","first"),planning_case("p2","second")],"complete":True}
    monkeypatch.setattr("harness.service.llm",fake)
    op=submit(service,pid,action="cases",design_id=did)
    assert op["status"]=="needs_continuation" and op["error_code"]=="resource_budget_exceeded"
    before=copy.deepcopy(service.get(pid))
    with pytest.raises(ValueError,match="预算仍不足"):
        service.workflow.submit(pid,{"action":"continue","operation_id":op["id"],"request_id":"blocked"})
    assert service.get(pid)==before and len(calls)==1
    config["resource_budget"]["case_count"]=2
    service.store.write("settings.json",config)
    resumed=submit(service,pid,action="continue",operation_id=op["id"])
    assert resumed["status"]=="completed" and len(calls)==1
    assert len(service.get(pid)["tasks"])==2
    assert not list(tmp_path.rglob("*.onnx"))
    assert len(op["partial_output"]["cases"])==2
    config["resource_budget"]["case_count"]=1
    service.store.write("settings.json",config)
    again=submit(service,pid,action="continue",operation_id=op["id"],request_id="budget-already-resumed")
    assert again["id"]==resumed["id"] and len(calls)==1
    service.pool.shutdown()


@pytest.mark.parametrize("patch", [{"model_spec":{"opset":14}}, {"point_ids":["not-a-point"]}, {"operators":["InvalidOperator"]}, {"model_spec":{"opset":13,"nodes":[{"op_type":"Relu"}],"inputs":[{"name":"x","shape":["dynamic"],"dtype":"float32"}],"outputs":[{"name":"y","shape":[1,2],"dtype":"float32"}]}}])
def test_invalid_case_edits_are_not_persisted(tmp_path,patch):
    service=Service(Store(tmp_path))
    pid=service.create("edit contract")["id"]
    did=designed(service,pid)
    tid=submit(service,pid,action="cases",design_id=did)["result"]["task_ids"][0]
    path=tmp_path/"projects"/pid/"cases"/(tid+".json")
    original=path.read_bytes()
    op=submit(service,pid,action="revise_case",task_id=tid,base_version=1,patch=patch)
    assert op["status"]=="failed"
    assert len(service.get(pid)["tasks"])==2 and path.read_bytes()==original
    valid=submit(service,pid,action="revise_case",task_id=tid,base_version=1,patch={"title":"新标题"})
    assert valid["status"]=="completed"
    assert service.get(pid)["tasks"][-1]["point_ids"]==["p1"]
    service.pool.shutdown()


def test_design_and_cases_honor_requirement_snapshot_after_mode_switch(tmp_path,monkeypatch):
    service=Service(Store(tmp_path))
    pid=service.create("frozen provider")["id"]
    rid=submit(service,pid,action="requirement",request="demo frozen",rules=["baseline"])["result"]["requirement_id"]
    config=service.config()
    config["mode"]="llm"
    service.store.write("settings.json",config)
    monkeypatch.setattr("harness.service.llm",lambda *a:pytest.fail("snapshot demo invoked current LLM provider"))
    design=submit(service,pid,action="design",requirement_id=rid,mode="design")
    assert design["status"]=="completed"
    cases=submit(service,pid,action="cases",design_id=design["result"]["design_id"])
    assert cases["status"]=="completed" and len(cases["result"]["task_ids"])==1
    service.pool.shutdown()


def test_case_continuation_preserves_structured_progress_across_truncated_response(tmp_path,monkeypatch):
    service=Service(Store(tmp_path))
    pid=service.create("truncated continuation")["id"]
    did=designed(service,pid)
    config=service.config()
    config["mode"]="llm"
    service.store.write("settings.json",config)
    service.store.update(pid,lambda p:p["batches"][0].update(config=copy.deepcopy(config)))
    calls=[]
    def fake(conf,system,payload,folder,tag):
        calls.append(copy.deepcopy(payload))
        if len(calls)==1: return {"cases":[planning_case("p1","first")],"complete":False}
        if len(calls)==2:
            error=ProviderOutputError("response_truncated","length")
            error.partial='{"cases":[{"title":"unfinished'
            raise error
        return {"cases":[planning_case("p2","second")],"complete":True}
    monkeypatch.setattr("harness.service.llm",fake)
    one=submit(service,pid,action="cases",design_id=did)
    two=submit(service,pid,action="continue",operation_id=one["id"])
    assert two["status"]=="needs_continuation" and not service.get(pid)["tasks"]
    three=submit(service,pid,action="continue",operation_id=two["id"])
    assert three["status"]=="completed"
    assert calls[-1]["continuation"]["previous_output"]["cases"][0]["spec"]=="Relu first"
    assert "unfinished" in calls[-1]["continuation"]["partial_text"]
    assert len(service.get(pid)["tasks"])==2 and len(service.get(pid)["designs"])==1
    service.pool.shutdown()
