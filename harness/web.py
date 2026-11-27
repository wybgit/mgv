import copy
import hashlib
import re
from pathlib import Path
from flask import Flask, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException
from .models import summary
from .dsl import load as load_dsl
from .service import RULES, Service, uid
from .storage import Store


def create_app(data_dir=None):
    app = Flask(__name__, static_folder="static", static_url_path="/static")
    app.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024
    store = Store(data_dir or Path(__file__).resolve().parent.parent / "data")
    service = Service(store)
    app.extensions["harness"] = service

    @app.before_request
    def local_origin_guard():
        if request.method in ("POST", "PUT", "DELETE"):
            origin = request.headers.get("Origin")
            if origin and origin.rstrip("/") != request.host_url.rstrip("/"):
                return jsonify(error="拒绝跨站写入"), 403
            if request.endpoint != "upload" and not request.is_json:
                return jsonify(error="请使用 application/json"), 415

    @app.errorhandler(Exception)
    def error(exc):
        if isinstance(exc, HTTPException):
            return jsonify(error=exc.description), exc.code
        if isinstance(exc, (ValueError, KeyError, TypeError)):
            return jsonify(error=str(exc)), 400
        app.logger.exception("Request failed")
        return jsonify(error="服务内部错误，查看服务日志"), 500

    def project(pid):
        if not re.fullmatch(r"[a-f0-9]{32}", pid):
            raise ValueError("无效项目 ID")
        return service.get(pid)

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    @app.get("/api/rules")
    def rules():
        return jsonify(RULES)

    @app.get("/api/settings")
    def settings():
        config = service.config()
        config["llm"]["has_api_key"] = bool(config["llm"].pop("api_key", ""))
        return jsonify(config)

    @app.put("/api/settings")
    def save_settings():
        c = copy.deepcopy(request.get_json())
        if c["mode"] not in ("demo", "llm") or type(c["repairs"]) is not int or not 0 <= c["repairs"] <= 5:
            raise ValueError("mode 应为 demo/llm；修复预算 0..5")
        budget = c.get("resource_budget", {"case_count":100})
        if not isinstance(budget, dict) or set(budget)-{"case_count"} or type(budget.get("case_count")) is not int or not 1 <= budget["case_count"] <= 10000:
            raise ValueError("管理员case_count资源预算应为1..10000")
        c["resource_budget"] = budget
        l = c["llm"]
        if l.get("protocol", "openai-completions") not in ("openai-completions", "anthropic-messages"):
            raise ValueError("不支持的LLM协议")
        if type(l.get("max_tokens", 4096)) is not int or not 128 <= l.get("max_tokens", 4096) <= 32768:
            raise ValueError("max_tokens应为128..32768的整数")
        if "thinking_mode" in l and type(l["thinking_mode"]) is not bool:
            raise ValueError("thinking_mode应为布尔值")
        if l["base_url"] and not re.match(r"^https?://", l["base_url"]):
            raise ValueError("Base URL 必须为 http(s)")
        if not 1 <= float(l["timeout"]) <= 600 or not 0 <= float(l["temperature"]) <= 2:
            raise ValueError("LLM timeout 1..600，temperature 0..2")
        if l.get("api_key") == "" or "api_key" not in l:
            l["api_key"] = service.config()["llm"].get("api_key", "")
        l.pop("has_api_key", None)
        if c.get("clear_api_key"):
            l["api_key"] = ""
        c.pop("clear_api_key", None)
        ids = set()
        if not isinstance(c["tools"], list) or len(c["tools"]) > 16:
            raise ValueError("tools 必须为数组，最多16个")
        for tool in c["tools"]:
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", tool["id"]) or tool["id"] in ids:
                raise ValueError("工具 ID 需唯一，仅字母数字下划线短横线")
            ids.add(tool["id"])
            if tool["kind"] not in ("reference", "command", "docker_atc") or type(tool["enabled"]) is not bool:
                raise ValueError("无效工具类型或 enabled")
            if not 0 <= float(tool["threshold"]) <= 1:
                raise ValueError("阈值应在0..1")
            tool["threshold"] = float(tool["threshold"])
            if tool["kind"] == "docker_atc":
                if tool.get("soc_version", "SS928V100") != "SS928V100":
                    raise ValueError("当前适配器仅SS928V100/SVP_NNN")
                if not isinstance(tool.get("extra_args", []), list) or any(not isinstance(x, str) for x in tool.get("extra_args", [])):
                    raise ValueError("extra_args 必须为字符串数组")
            if not 1 <= tool.get("timeout", 1200) <= 7200:
                raise ValueError("工具 timeout 1..7200秒")
            for stage in tool.get("commands", []):
                if not isinstance(stage["name"], str) or not isinstance(stage["argv"], list) or not stage["argv"] or any(not isinstance(a, str) for a in stage["argv"]):
                    raise ValueError("stage 必须包含 name 和非空 argv 字符串数组")
                for arg in stage["argv"]:
                    arg.format_map(dict.fromkeys(["model", "inputs", "outputs", "workdir"], "placeholder"))
        store.write("settings.json", c)
        return jsonify(saved=True)

    @app.get("/api/projects")
    def projects():
        rows = [store.read(str(p.relative_to(store.root))) for p in store.root.glob("projects/*/project.json")]
        return jsonify(sorted(rows, key=lambda p: p["created_at"], reverse=True))

    @app.post("/api/projects")
    def create():
        title = request.get_json()["title"].strip()
        if not title or len(title) > 200:
            raise ValueError("标题长度1..200")
        return jsonify(service.create(title)), 201

    @app.get("/api/projects/<pid>")
    def detail(pid):
        return jsonify(project(pid))

    @app.post("/api/projects/<pid>/generate")
    def generate(pid):
        project(pid)
        body = request.get_json()
        text = body["request"].strip()
        selected = body.get("rules", ["baseline"])
        if not text or len(text) > 20000:
            raise ValueError("需求不能为空且 <=20000 字")
        if not selected or any(r not in {x["id"] for x in RULES} for r in selected):
            raise ValueError("请选择有效规则")
        return jsonify(service.workflow.submit(pid, {"action":"design", "request_id":body.get("request_id", uid()), "request":text, "rules":selected, "mode":"cases" if body.get("plan_only") else "auto", "unchanged":bool(body.get("unchanged"))})), 202

    @app.post("/api/projects/<pid>/execute")
    def execute(pid):
        project(pid)
        return jsonify(queued=service.start(pid)), 202

    @app.post("/api/projects/<pid>/reference")
    def upload(pid):
        project(pid)
        file = request.files["file"]
        if not file.filename.lower().endswith(".onnx"):
            raise ValueError("仅接收 .onnx")
        name = f"references/{uid()}.onnx"
        dest = store.root / "projects" / pid / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        file.save(dest)
        try:
            info = summary(dest)
            import onnx
            onnx.checker.check_model(onnx.load(str(dest)), full_check=True)
        except Exception:
            dest.unlink(missing_ok=True)
            raise ValueError("ONNX无法解析或校验失败，原参考模型未改变") from None
        ref = {"file": name, "summary": info, "sha256": hashlib.sha256(dest.read_bytes()).hexdigest()}
        try:
            parsed = load_dsl(dest)
            json_name = name[:-5] + ".json"
            store.write(f"projects/{pid}/{json_name}", parsed)
            ref["dsl_file"] = json_name
            ref["dsl_status"] = "parsed"
        except Exception as exc:
            # Unsupported import never changes the original model. Reference
            # structure and unchanged validation remain separately available.
            ref["dsl_status"] = "unsupported"
            ref["dsl_error"] = str(exc)
        store.update(pid, lambda p: p.update(reference=ref))
        return jsonify(ref)

    @app.get("/api/projects/<pid>/files")
    def files(pid):
        project(pid)
        root = store.root / "projects" / pid
        return jsonify([str(p.relative_to(root)).replace("\\", "/") for p in root.rglob("*") if p.is_file() and not p.name.endswith(".tmp")])

    @app.get("/api/projects/<pid>/files/<path:name>")
    def download(pid, name):
        project(pid)
        return send_from_directory(store.root / "projects" / pid, name, as_attachment=True)

    from .workbench_api import register_workbench_api
    register_workbench_api(app, service, project)
    from .workflow_api import register as register_workflow_api
    register_workflow_api(app, service, project)
    from .artifact_views import register as register_artifact_views
    register_artifact_views(app, service, project)
    return app
