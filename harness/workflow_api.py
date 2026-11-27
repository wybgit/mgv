"""Explicit workflow commands and resumable public provider event transport."""
import json
import re
from flask import Response, jsonify, request
from .llm_stream import read_events


def register(app, service, project):
    @app.get("/api/projects/<pid>/workflow")
    def workflow_view(pid):
        project(pid)
        return jsonify(service.workflow.view(pid))

    @app.post("/api/projects/<pid>/workflow/actions")
    def workflow_action(pid):
        project(pid)
        return jsonify(service.workflow.submit(pid, request.get_json())), 202

    @app.get("/api/projects/<pid>/operations/<oid>")
    def operation(pid, oid):
        p = project(pid)
        row = next((o for o in p.get("operations", []) if o["id"] == oid), None)
        return (jsonify(row), 200) if row else (jsonify(error="操作不存在"), 404)

    @app.post("/api/projects/<pid>/bindings")
    def bindings(pid):
        project(pid)
        body = request.get_json()
        if set(body)-{"workspace_id", "session_id"}:
            raise ValueError("不支持的绑定字段")
        for key in ("workspace_id", "session_id"):
            if not isinstance(body.get(key), str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,200}", body[key]):
                raise ValueError("无效绑定身份")
        service.store.update(pid, lambda p: p.update(bindings=body))
        return jsonify(body)

    @app.get("/api/projects/<pid>/stream")
    def stream(pid):
        project(pid)
        after = request.args.get("after", request.headers.get("Last-Event-ID", "0"))
        if not re.fullmatch(r"\d{1,12}", after):
            raise ValueError("无效事件游标")
        root = service.store.root / "projects" / pid
        rows = read_events(root, int(after))
        cursor = rows[-1]["seq"] if rows else int(after)
        if "text/event-stream" in request.headers.get("Accept", ""):
            data = "".join("id: " + str(e["seq"]) + "\nevent: " + e["type"] + "\ndata: " + json.dumps(e, ensure_ascii=False) + "\n\n" for e in rows)
            # A finite replay response deliberately releases the single worker.
            # EventSource/clients reconnect using Last-Event-ID without duplicates.
            return Response(data or ": heartbeat\n\n", mimetype="text/event-stream", headers={"Cache-Control":"no-store", "X-Accel-Buffering":"no"})
        return jsonify(schema_version="2.0", events=rows, cursor=cursor, streaming=True)
