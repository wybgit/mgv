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
    role = {"plan": "Planner", "generate": "Generator", "intent-review": "Reviewer", "analysis": "Analyst", "coverage-analysis": "CoverageAnalyst"}.get(tag, tag)
    relative = folder.relative_to(root).parts if root else ()
    record = {"schema_version": "1.0", "call_id": call_id, "role": role, "tag": tag, "status": "running", "started_at": now(), "finished_at": None, "model": config["llm"]["model"], "streaming": False, "reasoning_available": False, "reasoning_summary": None, "output": None, "batch_id": relative[1] if len(relative) > 1 and relative[0] == "batches" else None, "task_id": relative[1] if len(relative) > 1 and relative[0] == "tasks" else None}
    record["campaign_id"] = root.name if root else None
    def save():
        if root:
            from .storage import Store
            serialized = json.dumps(clean(record), ensure_ascii=False)
            secret = config["llm"].get("api_key")
            if secret:
                serialized = serialized.replace(secret, "[REDACTED]")
            Store(root).write(f"calls/{call_id}.json", json.loads(serialized))
    save()
    try:
        result = _llm(config, system, payload, folder, tag)
        record.update(status="completed", output=clean(result))
        metadata = folder / f"{tag}-metadata.json"
        if metadata.exists():
            details = json.loads(metadata.read_text(encoding="utf-8"))
            record.update(model=details.get("model") or record["model"], reasoning_available=bool(details.get("reasoning_summary")), reasoning_summary=details.get("reasoning_summary"))
        return result
    except Exception as exc:
        record.update(status="failed", error=redact(str(exc)))
        raise
    finally:
        for kind, filename in (("request_file", f"{tag}-request.json"), ("response_file", f"{tag}-response.txt")):
            path = folder / filename
            if root and path.is_file():
                record[kind] = path.relative_to(root).as_posix()
        response_file = folder / f"{tag}-response.txt"
        if record["output"] is None and response_file.is_file():
            record["output"] = response_file.read_text(encoding="utf-8")
        record["finished_at"] = now()
        save()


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
    stage_limits = {"plan": 2048, "intent-review": 1024, "analysis": 2048}
    payload = {"model": c["model"], "temperature": c["temperature"], "messages": messages, "max_tokens": min(c.get("max_tokens", 4096), stage_limits.get(tag, 4096))}
    if "thinking_mode" in c and "intern-ai.org.cn" in c["base_url"]:
        payload["thinking_mode"] = c["thinking_mode"]
    endpoint = c["base_url"].rstrip("/") + "/chat/completions"
    if protocol == "anthropic-messages":
        payload.update(system=system, messages=messages[1:])
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
        endpoint = c["base_url"].rstrip("/") + "/messages"
    req = urllib.request.Request(endpoint, data=json.dumps(payload).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=c["timeout"]) as response:
        body = json.load(response)
    message = body.get("choices", [{}])[0].get("message", {})
    reasoning = message.get("reasoning_summary") or message.get("reasoning_content")
    (folder / f"{tag}-metadata.json").write_text(safe(json.dumps({"model": body.get("model"), "usage": body.get("usage"), "finish_reason": body.get("choices", [{}])[0].get("finish_reason"), "reasoning_summary": reasoning}, ensure_ascii=False, indent=2)), encoding="utf-8")
    raw = body["choices"][0]["message"]["content"] if protocol == "openai-completions" else "\n".join(x["text"] for x in body["content"] if x["type"] == "text")
    raw = safe(raw)
    (folder / f"{tag}-response.txt").write_text(raw, encoding="utf-8")
    if raw.strip().startswith("```"):
        raw = "\n".join(raw.strip().splitlines()[1:-1])
    return json.loads(raw)


class Service:
    def __init__(self, store):
        self.store = store
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="harness")
        if store.read("settings.json") is None:
            store.write("settings.json", DEFAULTS)
        for path in store.root.glob("projects/*/project.json"):
            p = store.read(str(path.relative_to(store.root)))
            changed = False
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
        p = {"id": uid(), "title": title, "created_at": now(), "batches": [], "tasks": [], "reference": None}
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

    def generate(self, pid, text, rules, limit, plan_only, unchanged=False):
        config = self.config()
        if config["mode"] == "llm" and (not config["llm"]["base_url"] or not config["llm"]["model"]):
            raise ValueError("请先配置 LLM Base URL 和模型")
        if unchanged and not self.get(pid)["reference"]:
            raise ValueError("无改动验证需要先上传模型")
        public = copy.deepcopy(config)
        public["llm"].pop("api_key", None)
        batch = {"id": uid(), "request": text, "rules": rules, "limit": limit, "plan_only": plan_only, "unchanged": unchanged, "status": "queued", "created_at": now(), "config": public}
        with self.store.lock:
            p = self.get(pid)
            if self.busy(pid):
                raise ValueError("此任务仍有生成或执行工作，请完成后追加")
            # Snapshot the reference for this generation batch.
            batch["reference"] = copy.deepcopy(p["reference"])
            self.store.update(pid, lambda p: p["batches"].append(batch))
        self.pool.submit(self.plan, pid, batch, config)
        return batch

    def plan(self, pid, batch, config):
        bid = batch["id"]
        folder = self.store.root / "projects" / pid / "batches" / bid
        folder.mkdir(parents=True, exist_ok=True)
        def update(**values):
            self.store.update(pid, lambda p: next(b for b in p["batches"] if b["id"] == bid).update(values))
        try:
            update(status="planning")
            p = self.get(pid)
            if batch["unchanged"]:
                answer = {"tasks": [{"title": "上传模型无改动验证", "intent": batch["request"], "spec": batch["request"], "rule": "baseline"}], "coverage": "原样执行上传模型，不生成替代模型"}
            elif config["mode"] == "demo":
                answer = {"tasks": [{"title": "演示 · " + rule, "intent": "内置 Relu 演示，不解析自然语言", "spec": "demo:" + rule, "rule": rule} for rule in batch["rules"]][:batch["limit"]], "coverage": "仅固定演示规则，不代表用户需求覆盖"}
            else:
                answer = llm(config, '你是编译器测试设计者。仅返回 JSON {"tasks":[{"title":"","intent":"","spec":"完整独立模型规格，含形状、算子参数和连接、测试输入范围","rule":"规则id"}],"coverage":"新增覆盖和仍缺少的覆盖说明"}。结合新需求、参考模型、已有task和结果补齐测试点，避免重复。不得声称有限测试可证明全面覆盖。严格遵守execution_capabilities：ATC-only只验证转换，不得把转换说成已验证推理、仿真或精度。最多 limit 项；明确枚举超过 limit 时拒绝截断：返回 tasks:[] 并在 coverage 解释。一个 task 一个模型，只验证一次。已有失败不通过改图抹除。', {"request": batch["request"], "limit": batch["limit"], "execution_capabilities": [{"tool": t["id"], "kind": t["kind"], "convert": t["kind"] == "docker_atc", "simulate": False, "npu_accuracy": False} for t in config["tools"] if t["enabled"]], "rules": [r for r in RULES if r["id"] in batch["rules"]], "reference": batch["reference"], "existing": [{"title": t["title"], "spec": t["spec"], "status": t["status"], "results": t.get("results", [])} for t in p["tasks"]]}, folder, "plan")
            tasks = answer["tasks"]
            if not isinstance(tasks, list) or len(tasks) > batch["limit"]:
                raise ValueError("规划数量不符合限制")
            known = {t["fingerprint"] for t in p["tasks"]}
            added, duplicates = [], 0
            for item in tasks:
                if any(not isinstance(item.get(k), str) or not item[k].strip() for k in ("title", "intent", "spec", "rule")):
                    raise ValueError("规划缺少有效 title/intent/spec/rule")
                key = digest({"spec": item["spec"].strip(), "reference": batch["reference"]["sha256"] if batch["reference"] else None, "unchanged": batch["unchanged"]})
                if key in known:
                    duplicates += 1
                    continue
                known.add(key)
                added.append({**item, "id": uid(), "batch_id": bid, "fingerprint": key, "status": "planned", "created_at": now(), "results": [], "attempts": []})
            self.store.update(pid, lambda p: p["tasks"].extend(added))
            self.store.write(f"projects/{pid}/batches/{bid}/test-design.json", {"schema_version": "1.0", "batch": batch, "plan": answer, "task_ids": [task["id"] for task in added], "duplicates": duplicates})
            for task in added:
                self.store.write(f"projects/{pid}/cases/{task['id']}.json", {"schema_version": "1.0", "campaign_id": pid, "task_id": task["id"], "batch_id": bid, "title": task["title"], "intent": task["intent"], "spec": task["spec"], "rule": task["rule"], "created_at": task["created_at"]})
            update(status="planned" if batch["plan_only"] else "completed", coverage=answer.get("coverage", ""), added=len(added), duplicates=duplicates)
            if not batch["plan_only"]:
                for task in added:
                    self.task_update(pid, task["id"], status="queued")
                for task in added:
                    self.execute(pid, task["id"], config)
                if not added:
                    self.make_report(pid, config)
        except Exception as exc:
            (folder / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
            update(status="failed", error=str(exc))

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

    def execute(self, pid, tid, config):
        p = self.get(pid)
        task = next(t for t in p["tasks"] if t["id"] == tid)
        batch = next(b for b in p["batches"] if b["id"] == task["batch_id"])
        folder = self.store.root / "projects" / pid / "tasks" / tid
        folder.mkdir(parents=True, exist_ok=True)
        self.task_update(pid, tid, status="running", stage="generation", started_at=now())
        try:
            error = None
            ir = None
            model = None
            for attempt in range(config["repairs"] + 1):
                work = folder / f"attempt-{attempt}"
                work.mkdir(exist_ok=True)
                try:
                    if batch["unchanged"]:
                        shutil.copyfile(self.store.root / "projects" / pid / batch["reference"]["file"], work / "model.onnx")
                        summary(work / "model.onnx")
                    else:
                        import re
                        intent_text = task["spec"] + " " + task["title"]
                        relevant = [s for s in operator_catalog() if re.search(r"(?<![A-Za-z])" + re.escape(s["name"]) + r"(?![A-Za-z])", intent_text, re.IGNORECASE)][:16]
                        ir = demo_ir(task["rule"]) if config["mode"] == "demo" else llm(config, "生成符合用户测试意图的静态 ONNX IR。" + IR_GUIDE, {"task": task, "operator_schemas": relevant, "reference": batch["reference"], "previous_error": error, "instruction": "修复仅限模型自身问题，必须保持原测试目标。"}, work, "generate")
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
                    self.store.update(pid, lambda p: next(t for t in p["tasks"] if t["id"] == tid)["attempts"].append({"attempt": attempt, "status": "invalid", "error": error}))
                    if batch["unchanged"]:
                        break
            if model is None:
                self.task_update(pid, tid, status="invalid_model", error=error, stage="finished", finished_at=now())
                return
            self.task_update(pid, tid, model=str(model.relative_to(self.store.root / "projects" / pid)))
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
        except Exception as exc:
            (folder / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
            self.task_update(pid, tid, status="execution_error", error=str(exc), stage="finished", finished_at=now())
        finally:
            # All terminal paths, including invalid model and environment failures, are analyzed.
            from .analysis import analyze
            current = next(t for t in self.get(pid)["tasks"] if t["id"] == tid)
            terminal_status = current["status"]
            self.task_update(pid, tid, status="running", stage="analysis")
            try:
                analysis = analyze(config, current, folder, llm)
                self.store.write(str((folder / "analysis.json").relative_to(self.store.root)), analysis)
                self.task_update(pid, tid, analysis=analysis)
            except Exception as exc:
                self.task_update(pid, tid, analysis={"source": "fallback", "bug_assessment": "inconclusive", "error": str(exc)})
            finally:
                with self.store.lock:
                    self.task_update(pid, tid, status=terminal_status, stage="finished", finished_at=now())
                    last = not any(t["status"] in ("queued", "running") for t in self.get(pid)["tasks"])
                    if last:
                        self.store.update(pid, lambda p: p.update(report_busy=True))
                if last:
                    self.make_report(pid, config)
