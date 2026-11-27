"""Versioned domain actions. A DSH conversation is a collaborator, not the database."""
import copy
import json
from .prompt_registry import template


def _required_text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(label + "不能为空")


def case_fingerprint(case, batch):
    """One exact-case identity for generated, edited and read-only legacy cases."""
    from .service import digest
    reference = batch.get("reference")
    return digest({"spec": case["spec"].strip(), "reference": reference["sha256"] if reference else None,
                   "unchanged": bool(batch.get("unchanged"))})


def validate_design(value):
    if not isinstance(value, dict):
        raise ValueError("设计必须为对象")
    _required_text(value.get("objective"), "objective")
    _required_text(value.get("count_rationale"), "count_rationale")
    for field in ("scope", "constraints", "coverage_dimensions", "exclusions", "open_questions"):
        if not isinstance(value.get(field), list) or any(not isinstance(x, str) for x in value[field]):
            raise ValueError("设计字段" + field + "必须为字符串数组")
    if type(value.get("recommended_case_count")) is not int or value["recommended_case_count"] < 0:
        raise ValueError("recommended_case_count必须为非负整数")
    if "no_additional_cases" in value and type(value["no_additional_cases"]) is not bool:
        raise ValueError("no_additional_cases必须为布尔值")
    if value["recommended_case_count"] > 0 and value.get("no_additional_cases") is True:
        raise ValueError("非零用例数量不能同时声明no_additional_cases=true")
    points = value.get("test_points")
    if not isinstance(points, list) or (not points and value["recommended_case_count"] != 0):
        raise ValueError("非零数量设计需test_points")
    if value["recommended_case_count"] == 0:
        references = value.get("existing_evidence")
        if (value.get("no_additional_cases") is not True or not isinstance(references, list)
                or not references or any(not isinstance(ref, str) or not ref.strip() for ref in references)):
            raise ValueError("零新增需no_additional_cases和existing_evidence字符串数组及数量理由")
        if points:
            raise ValueError("零新增设计不能同时声明新测试点")
    ids = set()
    for point in points:
        for key in ("point_id", "intent", "variation", "rationale"):
            _required_text(point.get(key), key)
        if point["point_id"] in ids:
            raise ValueError("重复point_id")
        ids.add(point["point_id"])
        if not isinstance(point.get("expected_evidence"), list) or not point["expected_evidence"]:
            raise ValueError("expected_evidence不能为空")
    if value.get("complete") is not True:
        raise ValueError("planning_incomplete: 设计尚未完整，需继续生成")
    return copy.deepcopy(value)


def validate_case(item, design):
    """The same per-case contract applies to generated and edited revisions."""
    if not isinstance(item, dict):
        raise ValueError("用例必须为对象")
    valid = {p["point_id"] for p in design["test_points"]}
    for key in ("title", "intent", "spec", "rule", "input_strategy"):
        _required_text(item.get(key), key)
    points = item.get("point_ids")
    if not isinstance(points, list) or not points or any(not isinstance(x, str) for x in points) or not set(points) <= valid:
        raise ValueError("用例point_ids必须引用本设计")
    operators = item.get("operators")
    if not isinstance(operators, list) or not operators or any(not isinstance(x, str) for x in operators):
        raise ValueError("用例需明确operators")
    from .dsl import operator_catalog, dtype_of, shape_of
    operator_catalog(operators)
    spec = item.get("model_spec")
    if not isinstance(spec, dict) or type(spec.get("opset")) is not int or spec["opset"] != 13:
        raise ValueError("model_spec需opset13、nodes、inputs和outputs")
    for key in ("nodes", "inputs", "outputs"):
        if not isinstance(spec.get(key), list) or not spec[key] or any(not isinstance(x, dict) for x in spec[key]):
            raise ValueError("model_spec需opset13、nodes、inputs和outputs")
    node_operators = [node.get("op_type") or node.get("Op_Type") for node in spec["nodes"]]
    if any(not isinstance(x, str) or not x for x in node_operators):
        raise ValueError("model_spec节点需明确op_type")
    operator_catalog(node_operators)
    if {x.lower() for x in node_operators} != {x.lower() for x in operators}:
        raise ValueError("operators与model_spec节点不一致")
    for tensor in spec["inputs"] + spec["outputs"]:
        _required_text(tensor.get("name"), "张量name")
        shape_of(tensor.get("shape"))
        dtype = tensor.get("dtype")
        if not isinstance(dtype, str) or not dtype:
            raise ValueError("张量需明确dtype")
        dtype_of(dtype)
    for key in ("preconditions", "expected_checks", "bug_signals", "limitations"):
        if not isinstance(item.get(key), list) or any(not isinstance(x, str) for x in item[key]):
            raise ValueError(key + "必须为字符串数组")
    return copy.deepcopy(item)


def validate_cases(value, design):
    if not isinstance(value, dict) or value.get("complete") is not True:
        raise ValueError("planning_incomplete: 用例尚未完整，需继续生成")
    cases = value.get("cases")
    if not isinstance(cases, list) or (not cases and design["recommended_case_count"] != 0):
        raise ValueError("非零设计需cases")
    if len(cases) != design["recommended_case_count"] and not value.get("count_rationale"):
        raise ValueError("用例数量与设计建议不一致，需count_rationale解释")
    valid = {p["point_id"] for p in design["test_points"]}
    covered = set()
    for item in cases:
        validate_case(item, design)
        covered.update(item["point_ids"])
    if covered != valid:
        raise ValueError("planning_incomplete: 用例遗漏设计测试点 " + ",".join(sorted(valid-covered)))
    return cases


def merge_progress(answer, context, field):
    """Merge completed planning segments; partial text is never a case/model."""
    previous = (context or {}).get("previous_output")
    if not isinstance(previous, dict) or not isinstance(answer, dict):
        return answer
    before, after = previous.get(field), answer.get(field)
    if not isinstance(before, list) or not isinstance(after, list):
        return answer
    items = []
    seen = {}
    for item in before + after:
        key = item.get("point_id") if field == "test_points" else item.get("spec")
        if not isinstance(key, str):
            continue
        if key in seen:
            items[seen[key]] = copy.deepcopy(item)
        else:
            seen[key] = len(items)
            items.append(copy.deepcopy(item))
    return {**previous, **answer, field:items}


class Workflow:
    def __init__(self, service):
        self.service = service
        self.store = service.store

    def view(self, pid):
        p = self.service.get(pid)
        requirements = copy.deepcopy(p.get("requirements", []))
        designs = copy.deepcopy(p.get("designs", []))
        for batch in p["batches"]:
            if batch.get("requirement_id"):
                continue  # a v2 requirement with no design is genuinely not designed yet
            if not any(r.get("batch_id") == batch["id"] for r in requirements):
                requirements.append({"id": "legacy-" + batch["id"], "version": 1, "request": batch.get("request", ""), "batch_id": batch["id"], "legacy": True})
            if not any(d.get("batch_id") == batch["id"] for d in designs):
                designs.append({"id": "legacy-"+batch["id"], "version": 1, "batch_id": batch["id"], "legacy": True, "objective": batch.get("request", ""), "limitation": "历史规划，缺结构化设计字段", "test_points": []})
        superseded_designs = {d.get("supersedes") for d in designs if d.get("supersedes")}
        superseded_cases = {t.get("supersedes") for t in p["tasks"] if t.get("supersedes")}
        tasks = [{**t, "based_on_old_design": t.get("design_id") in superseded_designs, "superseded": t["id"] in superseded_cases} for t in p["tasks"]]
        return {"schema_version": "2.0", "requirements": requirements, "designs": designs, "tasks": tasks, "case_links": p.get("case_links", []), "operations": p.get("operations", []), "bindings": p.get("bindings", {}), "budget": {"case_count": self.service.config().get("resource_budget", {}).get("case_count", 100), "meaning": "管理员资源保护，不是用户用例数量要求"}}

    def submit(self, pid, body):
        from .service import uid, now, digest
        action = body.get("action")
        resumed_from = None
        if "_resume_completed_output" in body:
            raise ValueError("内部续规划字段不可直接提交")
        if action == "continue":
            _required_text(body.get("request_id"), "request_id")
            if len(body["request_id"]) > 200:
                raise ValueError("request_id过长")
            with self.store.lock:
                project = self.service.get(pid)
                previous = next((o for o in project.get("operations", []) if o["id"] == body.get("operation_id")), None)
                if previous and previous.get("continued_by"):
                    child = next((o for o in project["operations"] if o["id"] == previous["continued_by"]), None)
                    if child is None:
                        raise ValueError("续规划关联缺失，请查看原始操作记录")
                    collision = next((o for o in project["operations"] if o["request_id"] == body["request_id"]), None)
                    if collision and collision["id"] != child["id"]:
                        raise ValueError("request_id冲突：相同ID不能提交不同内容")
                    return child
            if not previous or previous["status"] != "needs_continuation":
                raise ValueError("无可继续的未完成规划")
            resumed_from = previous["id"]
            original = copy.deepcopy(previous["continuation"]["request"])
            accumulated = previous["continuation"].get("completed_output", previous.get("partial_output"))
            if previous.get("error_code") == "resource_budget_exceeded":
                budget = self.service.config().get("resource_budget", {}).get("case_count", 100)
                if len((accumulated or {}).get("cases", [])) > budget:
                    raise ValueError("管理员资源预算仍不足；请先调整预算，再继续提交已保存的完整用例，不会重新调用模型")
                original["_resume_completed_output"] = copy.deepcopy(accumulated)
            original.update(request_id=body.get("request_id"), continuation_context={"source_operation_id": previous["id"], "previous_output": accumulated, "partial_text": previous["continuation"].get("partial_text"), "remaining": previous.get("error"), "instruction":"继续剩余规划并返回合并后的完整结构，不丢弃前段测试点"})
            body = original
            action = body["action"]
        if action not in {"requirement", "design", "cases", "model", "execute", "analyze", "revise_design", "revise_case", "import_design"}:
            raise ValueError("未知workflow动作")
        _required_text(body.get("request_id"), "request_id")
        if len(body["request_id"]) > 200:
            raise ValueError("request_id过长")
        fingerprint = digest(body)
        with self.store.lock:
            p = self.service.get(pid)
            old = next((o for o in p.get("operations", []) if o["request_id"] == body["request_id"]), None)
            if resumed_from:
                source = next(o for o in p["operations"] if o["id"] == resumed_from)
                child_id = source.get("continued_by")
                if child_id:
                    child = next((o for o in p["operations"] if o["id"] == child_id), None)
                    if child is None:
                        raise ValueError("续规划关联缺失，请查看原始操作记录")
                    if old and old["id"] != child_id:
                        raise ValueError("request_id冲突：相同ID不能提交不同内容")
                    return child  # repeated clicks/reconnects never rerun a source segment
            if old:
                if old["fingerprint"] != fingerprint:
                    raise ValueError("request_id冲突：相同ID不能提交不同内容")
                return old
            if action not in ("revise_design", "revise_case", "requirement") and (self.service.busy(pid) or any(o["status"] in ("queued", "running") for o in p.get("operations", []))):
                raise ValueError("当前主题仍有工作执行，请稍后")
            if action in ("model", "execute", "analyze", "revise_case"):
                task = next((t for t in p["tasks"] if t["id"] == body.get("task_id")), None)
                if task is None:
                    raise ValueError("用例不存在")
                if body.get("base_version", task.get("version", 1)) != task.get("version", 1):
                    raise ValueError("版本冲突，请刷新后重试")
                if action == "revise_case" and any(t.get("supersedes") == task["id"] for t in p["tasks"]):
                    raise ValueError("用例版本已被替代，请编辑最新版本")
                if action == "model" and (task.get("model") or task.get("attempts")):
                    raise ValueError("已有模型/尝试，需派生新用例版本后生成")
                if action == "execute" and (not task.get("model") or task.get("runs") or task.get("results") or task["status"] == "completed"):
                    raise ValueError("执行要求已生成模型且尚未执行；不会隐式生成或重复运行")
                if action == "analyze" and not (task.get("results") or task.get("attempts") or task.get("error")):
                    raise ValueError("尚无模型或执行证据可分析")
            if action in ("cases", "revise_design"):
                design = next((d for d in p.get("designs", []) if d["id"] == body.get("design_id")), None)
                if not design:
                    raise ValueError("结构化设计不存在，历史规划需先生成新设计")
                if body.get("base_version", design["version"]) != design["version"]:
                    raise ValueError("设计版本冲突")
                if action == "revise_design" and any(d.get("supersedes") == design["id"] for d in p["designs"]):
                    raise ValueError("设计版本已被替代，请编辑最新版本")
            if action == "import_design":
                binding = p.get("bindings", {})
                source = body.get("source", {})
                if not binding or any(source.get(k) != binding.get(k) for k in ("workspace_id", "session_id")):
                    raise ValueError("原生设计来源与主题绑定不匹配")
                validate_design(body.get("content"))
            operation = {"id": uid(), "operation_id": None, "request_id": body["request_id"], "fingerprint": fingerprint, "action": action, "status": "queued", "created_at": now()}
            operation["operation_id"] = operation["id"]
            if resumed_from:
                operation["resumed_from"] = resumed_from
            def enqueue(project):
                project.setdefault("operations", []).append(operation)
                if resumed_from:
                    next(row for row in project["operations"] if row["id"] == resumed_from)["continued_by"] = operation["id"]
            self.store.update(pid, enqueue)
            self.service.pool.submit(self._run, pid, operation["id"], copy.deepcopy(body), copy.deepcopy(self.service.config()))
            return operation

    def _op(self, pid, oid, **values):
        self.store.update(pid, lambda p: next(o for o in p["operations"] if o["id"] == oid).update(values))

    def _run(self, pid, oid, body, config):
        from .service import now
        self._op(pid, oid, status="running", started_at=now())
        try:
            result = self.perform(pid, body, config, oid)
            self._op(pid, oid, status="completed", result=result, finished_at=now())
        except Exception as exc:
            from .analysis import redact
            error = redact(str(exc))
            code = getattr(exc, "code", "planning_incomplete" if "planning_incomplete" in error else "validation_error")
            if hasattr(exc, "partial"):
                self._op(pid, oid, partial_output=exc.partial)
            resumable = code in ("planning_incomplete", "response_truncated", "resource_budget_exceeded")
            continuation = None
            if resumable:
                resume_request = getattr(exc, "resume_request", body)
                operation = next(o for o in self.service.get(pid)["operations"] if o["id"] == oid)
                partial = operation.get("partial_output")
                completed = partial if isinstance(partial, dict) else resume_request.get("continuation_context", {}).get("previous_output")
                continuation = {"source_operation_id": oid, "request": resume_request, "completed_output": completed, "partial_text": partial if isinstance(partial, str) else None}
            self._op(pid, oid, status="needs_continuation" if resumable else "failed", error=error, error_code=code, finished_at=now(), continuation=continuation)

    def _requirement(self, pid, body, config):
        from .service import uid, now
        text = body.get("request", "").strip()
        _required_text(text, "需求")
        if len(text) > 20000:
            raise ValueError("需求最多20000字符")
        from .service import RULES
        rules = body.get("rules", ["baseline"])
        if not rules or any(r not in {x["id"] for x in RULES} for r in rules):
            raise ValueError("无效规则")
        p = self.service.get(pid)
        supersedes = body.get("requirement_id")
        if supersedes:
            previous = next((r for r in p.get("requirements", []) if r["id"] == supersedes), None)
            if previous is None or body.get("base_version", previous["version"]) != previous["version"]:
                raise ValueError("需求版本冲突")
            if any(r.get("supersedes") == supersedes for r in p.get("requirements", [])):
                raise ValueError("需求已被替代，请刷新最新版本")
        public = copy.deepcopy(config)
        public["llm"].pop("api_key", None)
        bid = uid()
        req = {"id": uid(), "version": len(p.get("requirements", []))+1, "request": text, "rules": rules, "batch_id": bid, "created_at": now(), "supersedes": supersedes, "template_overrides": body.get("template_overrides", {})}
        if not isinstance(req["template_overrides"], dict) or any(k not in {"design", "cases", "model", "analysis"} for k in req["template_overrides"]):
            raise ValueError("无效模板覆盖")
        for name, override in req["template_overrides"].items():
            template(name, override)
        batch = {"id": bid, "request": text, "rules": rules, "plan_only": body.get("mode") != "auto", "unchanged": bool(body.get("unchanged")), "status": "planned", "created_at": now(), "config": public, "reference": copy.deepcopy(p.get("reference")), "requirement_id": req["id"]}
        if batch["unchanged"] and not batch["reference"]:
            raise ValueError("无改动验证需要参考模型")
        self.store.update(pid, lambda p: (p.setdefault("requirements", []).append(req), p["batches"].append(batch)))
        self.store.write(f"projects/{pid}/requirements/{req['id']}.json", req)
        return req

    def _save_design(self, pid, content, req, source=None, supersedes=None):
        from .service import uid, now
        content = validate_design(content)
        if content["recommended_case_count"] == 0:
            from .evidence_refs import reuse_refs
            content["evidence_refs"] = reuse_refs(self.service.get(pid), self.store.root / "projects" / pid, content["existing_evidence"])
        previous = next((d for d in self.service.get(pid).get("designs", []) if d["id"] == supersedes), None)
        design = {**content, "id": uid(), "version": previous["version"]+1 if previous else 1, "requirement_id": req["id"], "batch_id": req["batch_id"], "created_at": now(), "source": source or {"provider": "worker"}, "supersedes": supersedes}
        self.store.update(pid, lambda p: p.setdefault("designs", []).append(design))
        self.store.write(f"projects/{pid}/designs/{design['id']}.json", design)
        # Compatibility artifact is immutable for each design, never overwrite old batches.
        self.store.write(f"projects/{pid}/batches/{req['batch_id']}/designs/{design['id']}.json", design)
        return design

    def perform(self, pid, body, config, oid):
        # Preserve the stage that failed, including nested auto design -> cases.
        # The outer command is not necessarily the correct continuation command.
        try:
            return self._perform(pid, body, config, oid)
        except Exception as exc:
            if not hasattr(exc, "resume_request"):
                exc.resume_request = copy.deepcopy(body)
            raise

    def _perform(self, pid, body, config, oid):
        from .service import llm, uid, now
        action = body["action"]
        p = self.service.get(pid)
        root = self.store.root / "projects" / pid
        if action == "requirement":
            return {"requirement_id": self._requirement(pid, body, config)["id"]}
        if action in ("design", "import_design"):
            req = next((r for r in p.get("requirements", []) if r["id"] == body.get("requirement_id")), None)
            if req is None:
                if action == "import_design":
                    raise ValueError("requirement_id不存在")
                req = self._requirement(pid, body, config)
            body["requirement_id"] = req["id"]
            batch = next(b for b in self.service.get(pid)["batches"] if b["id"] == req["batch_id"])
            frozen = copy.deepcopy(batch["config"])
            frozen["llm"]["api_key"] = config["llm"].get("api_key", "")
            if action == "import_design":
                answer = body["content"]
                source = {"provider": "dsh", **body["source"]}
            elif frozen["mode"] == "demo":
                answer = {"objective": "演示设计："+req["request"], "scope": ["固定Relu演示"], "constraints": ["opset13"], "coverage_dimensions": req["rules"], "test_points": [{"point_id": "p"+str(i+1), "intent": r, "variation": r, "rationale": "演示规则", "expected_evidence": ["ONNX检查与工具日志"]} for i,r in enumerate(req["rules"])], "exclusions": ["非自然语言理解"], "open_questions": [], "recommended_case_count": len(req["rules"]), "count_rationale": "每规则一个固定演示", "complete": True}
                source = None
            else:
                system, asset = template("design", req.get("template_overrides", {}).get("design"))
                folder = root / "batches" / req["batch_id"] / "operations" / oid
                self.store.write(str((folder / "template.json").relative_to(self.store.root)), asset)
                answer = llm(frozen, system, {"requirement": req, "reference": batch.get("reference"), "existing": p["tasks"], "continuation": body.get("continuation_context"), "tool_capabilities": [{"tool": t["id"], "convert": t["kind"] == "docker_atc", "simulate": False, "accuracy": False} for t in frozen["tools"] if t["enabled"]]}, folder, "design")
                source = {"provider": "worker", "template": asset}
            answer = merge_progress(answer, body.get("continuation_context"), "test_points")
            self._op(pid, oid, partial_output=answer)
            design = self._save_design(pid, answer, req, source)
            result = {"design_id": design["id"], "version": design["version"], "requirement_id": req["id"]}
            if body.get("mode", "auto") in ("auto", "cases") and action != "import_design":
                result.update(self.perform(pid, {"action": "cases", "design_id": design["id"], "mode": body.get("mode", "auto")}, config, oid))
            return result
        if action == "revise_design":
            design = next(d for d in p["designs"] if d["id"] == body["design_id"])
            if any(d.get("supersedes") == design["id"] for d in p["designs"]):
                raise ValueError("设计版本已被替代，请刷新后重试")
            allowed = {"objective", "scope", "constraints", "coverage_dimensions", "test_points", "exclusions", "open_questions", "recommended_case_count", "count_rationale", "complete", "continuation", "no_additional_cases", "existing_evidence"}
            if not isinstance(body.get("patch"), dict) or set(body["patch"])-allowed:
                raise ValueError("无效设计patch")
            req = next(r for r in p["requirements"] if r["id"] == design["requirement_id"])
            new = self._save_design(pid, {**design, **body["patch"]}, req, {"provider": "user_edit"}, design["id"])
            return {"design_id": new["id"], "version": new["version"]}
        if action == "cases":
            design = next(d for d in p["designs"] if d["id"] == body["design_id"])
            req = next(r for r in p["requirements"] if r["id"] == design["requirement_id"])
            batch = next(b for b in p["batches"] if b["id"] == design["batch_id"])
            # All case/model executions use the frozen batch environment.
            frozen = copy.deepcopy(batch["config"])
            frozen["llm"]["api_key"] = config["llm"].get("api_key", "")
            if design["recommended_case_count"] == 0:
                # A complete zero-addition design reuses real cases without another
                # provider call. Their execution state is preserved in the report.
                from .evidence_refs import reuse_refs
                references = reuse_refs(p, root, design["existing_evidence"])
                answer = {"cases": [], "complete": True}
            elif "_resume_completed_output" in body:
                answer = copy.deepcopy(body["_resume_completed_output"])
            elif frozen["mode"] == "demo":
                answer = {"cases": [{"title": "演示 · "+point["intent"], "intent": point["intent"], "spec": "Relu [1,3,8,8] "+point["variation"], "rule": req["rules"][i % len(req["rules"])] , "point_ids": [point["point_id"]], "operators": ["Relu"], "model_spec": {"opset":13,"nodes":[{"op_type":"Relu"}],"inputs":[{"name":"x","shape":[1,3,8,8],"dtype":"float32"}],"outputs":[{"name":"y","shape":[1,3,8,8],"dtype":"float32"}]}, "preconditions":[],"input_strategy":"固定seed42", "expected_checks":["合法性"],"bug_signals":[],"limitations":["固定演示"]} for i,point in enumerate(design["test_points"])], "complete": True}
            else:
                system, asset = template("cases", req.get("template_overrides", {}).get("cases"))
                folder = root / "batches" / batch["id"] / "operations" / (oid + "-cases")
                self.store.write(str((folder / "template.json").relative_to(self.store.root)), asset)
                answer = llm(frozen, system, {"design": design, "existing": p["tasks"], "reference": batch["reference"], "continuation": body.get("continuation_context")}, folder, "cases")
            answer = merge_progress(answer, body.get("continuation_context"), "cases")
            self._op(pid, oid, partial_output=answer)
            items = validate_cases(answer, design)
            budget = config.get("resource_budget", {}).get("case_count", 100)
            if len(items) > budget:
                from .llm_stream import ProviderOutputError
                raise ProviderOutputError("resource_budget_exceeded", "管理员资源预算触发；完整用例已保存，等待管理员调整预算后继续，不重新生成或截断用例")
            batches = {item["id"]: item for item in p["batches"]}
            # Recompute the read-only identity of old edited cases too. Their
            # immutable stored fingerprint/files must not be migrated in place.
            known = {case_fingerprint(t, batches[t["batch_id"]]): t["id"] for t in p["tasks"]}
            tasks, duplicates, links = [], 0, []
            if design["recommended_case_count"] == 0:
                links = [{"design_id": design["id"], "point_ids": [], "task_id": tid, "relation": "existing"}
                         for tid in dict.fromkeys(ref["task_id"] for ref in references)]
                duplicates = len(links)
            for item in items:
                key = case_fingerprint(item, batch)
                if key in known:
                    duplicates += 1
                    links.append({"design_id":design["id"], "point_ids":item["point_ids"], "task_id":known[key], "relation":"existing"})
                    continue
                task = {**item, "id": uid(), "version": 1, "batch_id": batch["id"], "design_id": design["id"], "design_version": design["version"], "fingerprint": key, "status": "planned", "created_at": now(), "attempts": [], "results": [], "runs": [], "analyses": [], "model_versions": []}
                known[key] = task["id"]
                links.append({"design_id":design["id"], "point_ids":item["point_ids"], "task_id":task["id"], "relation":"new"})
                tasks.append(task)
                self.store.write(f"projects/{pid}/cases/{task['id']}.json", {"schema_version":"2.0", **task})
            self.store.write(f"projects/{pid}/designs/{design['id']}-cases/{oid}.json", {"design_id":design["id"], "links":links})
            self.store.update(pid, lambda p: (p["tasks"].extend(tasks), p.setdefault("case_links", []).extend(links), next(b for b in p["batches"] if b["id"] == batch["id"]).update(added=len(tasks), duplicates=duplicates, status="planned", coverage=design["objective"])))
            if body.get("mode") == "auto":
                for task in tasks:
                    self.service.task_update(pid, task["id"], status="queued")
                for task in tasks:
                    self.service.execute(pid, task["id"], frozen)
                self.store.update(pid, lambda p: next(b for b in p["batches"] if b["id"] == batch["id"]).update(status="completed"))
                if not tasks:
                    self.service.make_report(pid, frozen)
            return {"task_ids": [t["id"] for t in tasks], "duplicates": duplicates, "design_id": design["id"]}
        if action == "revise_case":
            task = next(t for t in p["tasks"] if t["id"] == body["task_id"])
            if any(t.get("supersedes") == task["id"] for t in p["tasks"]):
                raise ValueError("用例版本已被替代，请刷新后重试")
            patch = body.get("patch")
            allowed = {"title", "intent", "spec", "rule", "point_ids", "operators", "model_spec", "preconditions", "input_strategy", "expected_checks", "bug_signals", "limitations"}
            if not isinstance(patch, dict) or set(patch)-allowed:
                raise ValueError("无效用例patch")
            new = {k: copy.deepcopy(v) for k,v in task.items() if k in allowed or k in ("batch_id", "design_id", "design_version")}
            new.update(patch)
            design = next((d for d in p.get("designs", []) if d["id"] == new.get("design_id")), None)
            if design is None:
                raise ValueError("历史用例缺结构化设计，请先创建新设计后派生用例")
            validate_case(new, design)
            batch = next(b for b in p["batches"] if b["id"] == task["batch_id"])
            new.update(id=uid(), version=task.get("version",1)+1, supersedes=task["id"], status="planned", created_at=now(), attempts=[], results=[], runs=[], analyses=[], model_versions=[], fingerprint=case_fingerprint(new, batch))
            self.store.update(pid, lambda p: p["tasks"].append(new))
            self.store.write(f"projects/{pid}/cases/{new['id']}.json", {"schema_version":"2.0", **new})
            return {"task_id": new["id"], "version": new["version"], "supersedes": task["id"]}
        task = next(t for t in p["tasks"] if t["id"] == body["task_id"])
        batch = next(b for b in p["batches"] if b["id"] == task["batch_id"])
        frozen = copy.deepcopy(batch["config"])
        frozen["llm"]["api_key"] = config["llm"].get("api_key", "")
        if action in ("model", "execute"):
            self.service.execute(pid, task["id"], frozen, action=action)
            current = next(t for t in self.service.get(pid)["tasks"] if t["id"] == task["id"])
            if current["status"] in ("invalid_model", "execution_error"):
                raise ValueError(current.get("error", "阶段失败，查看用例证据"))
            return {"task_id": task["id"], "model": current.get("model"), "run_id": (current.get("runs") or [{}])[-1].get("id")}
        if action == "analyze":
            return self.analyze(pid, task["id"], frozen)

    def analyze(self, pid, tid, config):
        from .analysis import analyze
        from .service import uid, now, llm
        project = self.service.get(pid)
        task = next(t for t in project["tasks"] if t["id"] == tid)
        requirement = next((r for r in project.get("requirements", []) if r.get("batch_id") == task["batch_id"]), {})
        aid = uid()
        folder = self.store.root / "projects" / pid / "tasks" / tid
        # analyze reads evidence from the task root but writes LLM files to a version folder.
        version_dir = folder / "analyses" / aid
        version_dir.mkdir(parents=True, exist_ok=True)
        def versioned_llm(conf, system, payload, unused_folder, tag):
            system_template, asset = template("analysis", requirement.get("template_overrides", {}).get("analysis"))
            self.store.write(str((version_dir / "template.json").relative_to(self.store.root)), asset)
            return llm(conf, system_template + "\n" + system, payload, version_dir, tag)
        try:
            result = analyze(config, task, folder, versioned_llm)
        except Exception as exc:
            result = {"source":"fallback", "bug_assessment":"inconclusive", "error":str(exc)}
        record = {"id":aid, "version":len(task.get("analyses",[]))+1, "created_at":now(), "task_id":tid, "run_id":(task.get("runs") or [{}])[-1].get("id"), "result":result}
        self.store.write(str((version_dir / "analysis.json").relative_to(self.store.root)), record)
        self.store.update(pid, lambda p: (next(t for t in p["tasks"] if t["id"]==tid).setdefault("analyses",[]).append(record), next(t for t in p["tasks"] if t["id"]==tid).update(analysis=result)))
        return {"task_id":tid, "analysis_id":aid, "version":record["version"]}
