"""Workbench projections; domain routes remain origin-guarded by the host app."""
import re
from flask import jsonify, request
from .workbench import calls, reports, deliverables


def register_workbench_api(app, service, project):
    def root(pid):
        project(pid)
        return service.store.root / "projects" / pid

    @app.get("/api/projects/<pid>/calls")
    def workbench_calls(pid):
        return jsonify(calls(root(pid)))

    @app.get("/api/projects/<pid>/events")
    def workbench_events(pid):
        rows = calls(root(pid))
        # A revision cursor, not a synthetic token stream. Running calls update in place.
        events = [{"type": "llm_call", "call": row} for row in rows]
        return jsonify(schema_version="1.0", cursor=str(len(rows)) + ":" + str(sum(r["status"] != "running" for r in rows)), events=events, streaming=False)

    @app.get("/api/projects/<pid>/reports")
    def workbench_reports(pid):
        return jsonify(reports(root(pid)))

    @app.post("/api/projects/<pid>/reports")
    def workbench_report_create(pid):
        root(pid)
        return jsonify(report_id=service.request_report(pid), status="queued"), 202

    @app.get("/api/projects/<pid>/reports/<rid>")
    def workbench_report(pid, rid):
        root(pid)
        if not re.fullmatch(r"[a-f0-9]{32}", rid):
            raise ValueError("无效报告ID")
        result = service.store.read(f"projects/{pid}/reports/{rid}/report.json")
        if result is None:
            return jsonify(error="报告不存在或正在排队"), 404
        return jsonify(result)

    @app.get("/api/projects/<pid>/deliverables")
    def workbench_deliverables(pid):
        return jsonify(deliverables(project(pid), root(pid)))
