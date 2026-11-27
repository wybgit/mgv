"""Planning, bounded generation repair and task execution orchestration."""
import copy
import hashlib
import json
import os
import shutil
import traceback
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from .models import IR_GUIDE, build, demo_ir, golden, summary, prepare_inputs
from .dsl import operator_catalog
from .plugins import run_tool
from .pipeline import Pipeline, Stage

RULES = json.loads(Path(__file__).with_name("rules.json").read_text(encoding="utf-8"))
DEFAULTS = {"mode": "demo", "llm": {"base_url": "https://chat.intern-ai.org.cn/api/v1", "protocol": "openai-completions", "model": "intern-latest", "api_key": "", "api_key_env": "INTERN_API_KEY", "temperature": 0.2, "timeout": 180, "max_tokens": 4096, "thinking_mode": False}, "repairs": 2,
            "tools": [{"id": "ort-smoke", "kind": "reference", "enabled": True, "threshold": .95}, {"id": "atc", "kind": "command", "enabled": False, "commands": [], "compare": True, "threshold": .95, "timeout": 1200}]}


def now():
    return datetime.now(timezone.utc).isoformat()


def uid():
    return uuid4().hex


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def llm(config, system, payload, folder, tag):
    from .analysis import redact
    from .workbench import clean
    folder = Path(folder)
    root = next((p for p in [folder, *folder.parents] if (p / "project.json").is_file()), None)
    call_id = uid()
    role = {"plan": "Planner", "design": "Designer", "cases": "CaseDesigner", "generate": "Generator", "intent-review": "Reviewer", "analysis": "Analyst", "coverage-analysis": "CoverageAnalyst"}.get(tag, tag)
    relative = folder.relative_to(root).parts if root else ()
    record = {"schema_version": "1.0", "call_id": call_id, "role": role, "tag": tag, "status": "running", "started_at": now(), "finished_at": None, "model": config["llm"]["model"], "streaming": False, "reasoning_available": False, "reasoning_summary": None, "output": None, "batch_id": relative[1] if len(relative) > 1 and relative[0] == "batches" else None, "task_id": relative[1] if len(relative) > 1 and relative[0] == "tasks" else None}
    record["campaign_id"] = root.name if root else None
    record["provider_source"] = "worker"
    asset_file = folder / "template.json"
    if asset_file.is_file():
        record["template"] = json.loads(asset_file.read_text(encoding="utf-8"))
    def save():
        if root:
            from .storage import Store
            serialized = json.dumps(clean(record), ensure_ascii=False)
            secret = config["llm"].get("api_key")
            if secret:
                serialized = serialized.replace(secret, "[REDACTED]")
            Store(root).write(f"calls/{call_id}.json", json.loads(serialized))
    save()
    from .llm_stream import append_event
    def event(kind, **values):
        if values.get("streaming"):
            record["streaming"] = True
        if root:
            append_event(root, {"type": kind, "call_id": call_id, "role": role, "task_id": record["task_id"], "at": now(), **values})
    event("call_started")
    config = copy.deepcopy(config)
    config["_stream_event"] = event
    try:
        result = _llm(config, system, payload, folder, tag)
        record.update(status="completed", output=clean(result))
        metadata = folder / f"{tag}-metadata.json"
        if metadata.exists():
            details = json.loads(metadata.read_text(encoding="utf-8"))
            record.update(model=details.get("model") or record["model"], reasoning_available=bool(details.get("reasoning_summary")), reasoning_summary=details.get("reasoning_summary"), finish_reason=details.get("finish_reason"), usage=details.get("usage"), streaming=details.get("streaming", record["streaming"]))
        return result
    except Exception as exc:
        record.update(status="failed", error=redact(str(exc)), error_code=getattr(exc,"code","transport_error" if isinstance(exc, (urllib.error.URLError, TimeoutError, OSError)) else "response_error"))
        raise
    finally:
        for kind, filename in (("request_file", f"{tag}-request.json"), ("response_file", f"{tag}-response.txt")):
            path = folder / filename
            if root and path.is_file():
                record[kind] = path.relative_to(root).as_posix()
        response_file = folder / f"{tag}-response.txt"
        if record["output"] is None and response_file.is_file():
            record["output"] = response_file.read_text(encoding="utf-8")
        partial_file = folder / f"{tag}-partial.txt"
        if record["status"] == "failed" and partial_file.is_file():
            record["partial_output"] = partial_file.read_text(encoding="utf-8")
            record["partial_file"] = partial_file.relative_to(root).as_posix() if root else None
        record["finished_at"] = now()
        save()
        event("call_finished", status=record["status"])


def _llm(config, system, payload, folder, tag):
    """OpenAI-compatible Chat Completions. Persist prompts/responses, never credentials."""
    c = config["llm"]
    system += "\n面向用户的标题、目的、说明和分析请使用中文；JSON字段名、算子、参数和日志原文保持准确。"
    from .analysis import redact
    key = c.get("api_key") or os.environ.get(c.get("api_key_env", "INTERN_API_KEY"), "")
    def safe(text):
        text = redact(text)
        return text.replace(key, "[REDACTED]") if key else text
    system = safe(system)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": safe(json.dumps(payload, ensure_ascii=False))}]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{tag}-request.json").write_text(json.dumps(messages, ensure_ascii=False, indent=2), encoding="utf-8")
    protocol = c.get("protocol", "openai-completions")
    headers = {"Content-Type": "application/json", "Authorization": "Bearer " + key}
    stage_limits = {"plan": 8192, "design": 8192, "cases": 16384, "intent-review": 2048, "analysis": 4096}
    payload = {"model": c["model"], "temperature": c["temperature"], "messages": messages, "max_tokens": min(c.get("max_tokens", 4096), stage_limits.get(tag, 4096))}
    if "thinking_mode" in c and "intern-ai.org.cn" in c["base_url"]:
        payload["thinking_mode"] = c["thinking_mode"]
    endpoint = c["base_url"].rstrip("/") + "/chat/completions"
    if protocol == "anthropic-messages":
        payload.update(system=system, messages=messages[1:])
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
        endpoint = c["base_url"].rstrip("/") + "/messages"
    payload["stream"] = c.get("stream", True)
    req = urllib.request.Request(endpoint, data=json.dumps(payload).encode(), headers=headers)
    from .llm_stream import decode_sse, ProviderOutputError
    partial = []
    pending = {"output_delta": "", "reasoning_summary_delta": ""}
    hold = max(160, len(key) + 4)
    def emit(kind, text):
        # Retain a suffix so a credential split across chunks is redacted whole.
        if kind == "output_delta":
            partial.append(text)
        (folder / f"{tag}-partial.txt").write_text(safe("".join(partial)), encoding="utf-8")
        pending[kind] += text
        callback = config.get("_stream_event")
        if callback and len(pending[kind]) > hold:
            cut = len(pending[kind]) - hold
            if key:
                start = pending[kind].find(key)
                if start >= 0 and start < cut < start + len(key):
                    cut = start
            if cut:
                callback(kind, delta=safe(pending[kind][:cut]), streaming=True)
                pending[kind] = pending[kind][cut:]
    try:
        with urllib.request.urlopen(req, timeout=c["timeout"]) as response:
            content_type = response.headers.get("Content-Type", "")
            if payload["stream"] and "text/event-stream" in content_type:
                raw, metadata = decode_sse(response, protocol, emit)
                for kind, text in pending.items():
                    if text and config.get("_stream_event"):
                        config["_stream_event"](kind, delta=safe(text), streaming=True)
                metadata["streaming"] = True
                body = None
            else:
                body = json.load(response)
    except ProviderOutputError as exc:
        (folder / f"{tag}-metadata.json").write_text(json.dumps({"finish_reason":None,"error_code":exc.code,"streaming":True}), encoding="utf-8")
        raise
    if body is None:
        reasoning = metadata.get("reasoning_summary")
    else:
        message = body.get("choices", [{}])[0].get("message", {})
        reasoning = message.get("reasoning_summary")
        metadata = {"model": body.get("model"), "usage": body.get("usage"), "finish_reason": body.get("choices", [{}])[0].get("finish_reason") if protocol == "openai-completions" else body.get("stop_reason"), "reasoning_summary": reasoning, "streaming": False}
        raw = body["choices"][0]["message"]["content"] if protocol == "openai-completions" else "\n".join(x["text"] for x in body["content"] if x["type"] == "text")
    (folder / f"{tag}-metadata.json").write_text(safe(json.dumps(metadata, ensure_ascii=False, indent=2)), encoding="utf-8")
    raw = safe(raw)
    (folder / f"{tag}-response.txt").write_text(raw, encoding="utf-8")
    if metadata.get("finish_reason") in ("length", "max_tokens"):
        failure = ProviderOutputError("response_truncated", "输出预算不足，需要续生成；未提交结构化产物")
        failure.partial = raw
        raise failure
    if raw.strip().startswith("```"):
        raw = "\n".join(raw.strip().splitlines()[1:-1])
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise ProviderOutputError("invalid_json", "模型响应不是完整JSON") from exc


class Service:
    def __init__(self, store):
        self.store = store
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="harness")
        from .workflow import Workflow
        self.workflow = Workflow(self)
        if store.read("settings.json") is None:
            store.write("settings.json", DEFAULTS)
        for path in store.root.glob("projects/*/project.json"):
            p = store.read(str(path.relative_to(store.root)))
            changed = False
            for operation in p.get("operations", []):
                if operation["status"] in ("queued", "running"):
                    operation.update(status="interrupted", finished_at=now())
                    changed = True
            if p.get("report_busy"):
                p["report_busy"] = False
                changed = True
            for batch in p["batches"]:
                if batch["status"] in ("planning", "queued"):
                    batch["status"] = "interrupted"
                    changed = True
            for task in p["tasks"]:
                if task["status"] in ("queued", "running"):
                    task["status"] = "interrupted"
                    changed = True
            if changed:
                store.write(str(path.relative_to(store.root)), p)
            for call_file in path.parent.glob("calls/*.json"):
                record = store.read(str(call_file.relative_to(store.root)))
                if record.get("status") == "running":
                    record.update(status="interrupted", finished_at=now(), error="服务重启，调用结果未知")
                    store.write(str(call_file.relative_to(store.root)), record)
            for report_file in path.parent.glob("reports/*/report.json"):
                record = store.read(str(report_file.relative_to(store.root)))
                if record.get("status") == "running":
                    record.update(status="interrupted", finished_at=now())
                    record["analysis"] = {"source": "fallback", "summary": "报告分析被服务重启中断；输入快照保留，未确认覆盖解释。"}
                    store.write(str(report_file.relative_to(store.root)), record)

    def config(self):
        return self.store.read("settings.json")

    def create(self, title):
        p = {"schema_version": "2.0", "id": uid(), "title": title, "created_at": now(), "batches": [], "tasks": [], "reference": None, "requirements": [], "designs": [], "operations": [], "bindings": {}}
        self.store.write(f"projects/{p['id']}/project.json", p)
        return p

    def get(self, pid):
        p = self.store.read(f"projects/{pid}/project.json")
        if p is None:
            raise ValueError("泛化任务不存在")
        return p

    def task_update(self, pid, tid, **values):
        self.store.update(pid, lambda p: next(t for t in p["tasks"] if t["id"] == tid).update(values))

    def busy(self, pid):
        p = self.get(pid)
        return bool(p.get("report_busy")) or any(b["status"] in ("queued", "planning") for b in p["batches"]) or any(t["status"] in ("queued", "running") for t in p["tasks"])

    def request_report(self, pid):
        with self.store.lock:
            if self.busy(pid):
                raise ValueError("任务执行或报告分析中，请稍后重试")
            rid = uid()
            self.store.update(pid, lambda p: p.update(report_busy=True))
            self.pool.submit(self.make_report, pid, self.config(), rid)
        return rid

    def make_report(self, pid, config, report_id=None):
        from .workbench import generate_report
        with self.store.lock:
            p = self.get(pid)
            if any(t["status"] in ("queued", "running") for t in p["tasks"]):
                return
            self.store.update(pid, lambda p: p.update(report_busy=True))
        try:
            return generate_report(self, pid, config, llm, report_id)
        finally:
            self.store.update(pid, lambda p: p.update(report_busy=False))

    def generate(self, pid, text, rules, limit=None, plan_only=False, unchanged=False):
        """Compatibility command: limit is ignored; design determines case count."""
        return self.workflow.submit(pid, {"action": "design", "request_id": uid(), "request": text,
            "rules": rules, "mode": "cases" if plan_only else "auto", "unchanged": unchanged})

    def start(self, pid):
        with self.store.lock:
            p = self.get(pid)
            if p.get("report_busy"):
                raise ValueError("覆盖报告分析中，请稍后执行")
            if any(b["status"] in ("queued", "planning") for b in p["batches"]):
                raise ValueError("请等待生成 task 完成")
            tasks = [t for t in p["tasks"] if t["status"] == "planned"]
            for task in tasks:
                batch = next(b for b in p["batches"] if b["id"] == task["batch_id"])
                config = copy.deepcopy(batch["config"])
                config["llm"]["api_key"] = self.config()["llm"]["api_key"]
                self.task_update(pid, task["id"], status="queued")
                self.pool.submit(self.execute, pid, task["id"], config)
        return len(tasks)

    def execute(self, pid, tid, config, action="auto"):
        p = self.get(pid)
        task = next(t for t in p["tasks"] if t["id"] == tid)
        batch = next(b for b in p["batches"] if b["id"] == task["batch_id"])
        folder = self.store.root / "projects" / pid / "tasks" / tid
        folder.mkdir(parents=True, exist_ok=True)
        self.task_update(pid, tid, status="running", stage="generation" if action != "execute" else "execution", started_at=now())
        model_only = action == "model"
        try:
            error = None
            ir = None
            model = None
            previous_ir = None
            if action == "execute":
                model = self.store.root / "projects" / pid / task["model"]
                ir_file = model.parent / "ir.json"
                ir = json.loads(ir_file.read_text(encoding="utf-8")) if ir_file.exists() else None
            for attempt in ([] if action == "execute" else range(config["repairs"] + 1)):
                work = folder / f"attempt-{attempt}"
                work.mkdir(exist_ok=True)
                try:
                    if batch["unchanged"]:
                        shutil.copyfile(self.store.root / "projects" / pid / batch["reference"]["file"], work / "model.onnx")
                        summary(work / "model.onnx")
                    else:
                        from .prompt_registry import template, operator_names, shape_feedback
                        names = operator_names(task)
                        relevant = operator_catalog(names) if names else []
                        req = next((r for r in p.get("requirements", []) if r.get("batch_id") == batch["id"]), {})
                        system, asset = template("model", req.get("template_overrides", {}).get("model"))
                        self.store.write(str((work / "template.json").relative_to(self.store.root)), asset)
                        ir = demo_ir(task["rule"]) if config["mode"] == "demo" else llm(config, system + "\n" + IR_GUIDE, {"task": task, "operator_schemas": relevant, "reference": batch["reference"], "previous_ir": previous_ir, "previous_error": error, "shape_feedback": shape_feedback(previous_ir), "instruction": "修复仅限模型自身问题，必须保持原测试目标。"}, work, "generate")
                        previous_ir = copy.deepcopy(ir)
                        (work / "ir.json").write_text(json.dumps(ir, ensure_ascii=False, indent=2), encoding="utf-8")
                        build(ir, work / "model.onnx")
                        if config["mode"] == "llm":
                            review = llm(config, '审查 IR 是否满足 task 明确要求、形状与算子合法约束。仅返回 JSON {"matches":true或false,"issues":[]}。不得擅自放宽测试目标。', {"task": task, "ir": ir}, work, "intent-review")
                            if review.get("matches") is not True:
                                raise ValueError("意图审查未通过: " + str(review.get("issues")))
                    model = work / "model.onnx"
                    self.store.update(pid, lambda p: next(t for t in p["tasks"] if t["id"] == tid)["attempts"].append({"attempt": attempt, "status": "valid"}))
                    break
                except (urllib.error.URLError, TimeoutError, OSError):
                    raise
                except Exception as exc:
                    error = str(exc)
                    (work / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
                    code = getattr(exc, "code", "shape_error" if "ShapeInferenceError" in error else "intent_mismatch" if "意图审查" in error else "invalid_dsl")
                    status = "provider_failed" if code in ("stream_interrupted", "provider_error", "protocol_error", "response_truncated") else "invalid"
                    self.store.update(pid, lambda p: next(t for t in p["tasks"] if t["id"] == tid)["attempts"].append({"attempt": attempt, "status": status, "error": error, "error_code": code}))
                    if code in ("stream_interrupted", "provider_error", "protocol_error", "response_truncated"):
                        raise
                    if batch["unchanged"]:
                        break
            if model is None:
                self.task_update(pid, tid, status="invalid_model", error=error, stage="finished", finished_at=now())
                return
            self.task_update(pid, tid, model=str(model.relative_to(self.store.root / "projects" / pid)))
            if action != "execute":
                version = {"id": uid(), "version": len(task.get("model_versions", []))+1, "file": str(model.relative_to(self.store.root / "projects" / pid)), "sha256": hashlib.sha256(model.read_bytes()).hexdigest(), "created_at": now(), "task_version": task.get("version", 1)}
                self.store.update(pid, lambda p: next(t for t in p["tasks"] if t["id"] == tid).setdefault("model_versions", []).append(version))
            if model_only:
                self.task_update(pid, tid, status="model_ready", stage="model_ready", finished_at=now())
                return
            context = {"folder": model.parent, "model": model, "ir": ir, "expected": {}, "tool_results": []}
            def validate(ctx):
                import onnx
                onnx.checker.check_model(onnx.load(str(ctx["model"])), full_check=True)
            def inputs(ctx):
                self.task_update(pid, tid, stage="inputs")
                ctx["feed"] = prepare_inputs(model, model.parent, seed=(ir or {}).get("Seed", 42), ir=ir)
            def reference(ctx):
                self.task_update(pid, tid, stage="reference")
                ctx["feed"], ctx["expected"] = golden(model, model.parent, seed=(ir or {}).get("Seed", 42), ir=ir)
            tools = [t for t in config["tools"] if t["enabled"]]
            needs_reference = any(t["kind"] == "reference" or t["kind"] == "command" and t.get("compare", True) for t in tools)
            stages = [Stage("onnx_check", validate), Stage("inputs", inputs, ("onnx_check",))]
            if needs_reference:
                stages.append(Stage("reference", reference, ("inputs",)))
            def tool_stage(tool):
                def execute(ctx):
                    self.task_update(pid, tid, stage="tool:" + tool["id"])
                    result = run_tool(tool, model, model.parent / tool["id"], ctx["feed"], ctx["expected"])
                    self.store.write(str((model.parent / tool["id"] / "result.json").relative_to(self.store.root)), result)
                    ctx["tool_results"].append(result)
                    self.task_update(pid, tid, results=ctx["tool_results"])
                    return {"status": "passed" if result["status"] in ("passed", "conversion_passed") else "failed", "tool_status": result["status"], "artifact": tool["id"] + "/result.json"}
                return execute
            for tool in tools:
                needs_golden = tool["kind"] == "reference" or tool["kind"] == "command" and tool.get("compare", True)
                stages.append(Stage("tool:" + tool["id"], tool_stage(tool), ("reference",) if needs_golden else ("inputs",)))
            stage_results = Pipeline(stages).run(context, lambda result: self.task_update(pid, tid, stage_results=result))
            failed = next((r for r in stage_results if r["stage"] in ("onnx_check", "inputs") and r["status"] == "failed"), None)
            self.task_update(pid, tid, status="execution_error" if failed else "completed", stage="finished", finished_at=now())
            run = {"id": uid(), "version": len(task.get("runs", []))+1, "task_version": task.get("version", 1), "model": str(model.relative_to(self.store.root / "projects" / pid)), "config": copy.deepcopy(batch["config"]), "results": copy.deepcopy(context["tool_results"]), "stage_results": copy.deepcopy(stage_results), "created_at": now()}
            self.store.write(f"projects/{pid}/tasks/{tid}/runs/{run['id']}.json", run)
            self.store.update(pid, lambda p: next(t for t in p["tasks"] if t["id"] == tid).setdefault("runs", []).append(run))
        except Exception as exc:
            (folder / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
            self.task_update(pid, tid, status="execution_error", error=str(exc), stage="finished", finished_at=now())
        finally:
            if action != "auto":
                return
            # All terminal paths, including invalid model and environment failures, are analyzed.
            from .analysis import analyze
            current = next(t for t in self.get(pid)["tasks"] if t["id"] == tid)
            terminal_status = current["status"]
            self.task_update(pid, tid, status="running", stage="analysis")
            try:
                self.workflow.analyze(pid, tid, config)
            except Exception as exc:
                self.task_update(pid, tid, analysis={"source": "fallback", "bug_assessment": "inconclusive", "error": str(exc)})
            finally:
                with self.store.lock:
                    self.task_update(pid, tid, status=terminal_status, stage="finished", finished_at=now())
                    last = not any(t["status"] in ("queued", "running") for t in self.get(pid)["tasks"])
                    if last:
                        self.store.update(pid, lambda p: p.update(report_busy=True))
                if last and action == "auto":
                    self.make_report(pid, config)
