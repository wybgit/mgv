"""Structured interface shared by DSH and diagnostics. stdout is always JSON."""
import argparse
import json
from pathlib import Path
import sys

from .dsl import build, load, operator_catalog


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["json-to-onnx", "onnx-to-json", "catalog", "call"])
    parser.add_argument("--input")
    parser.add_argument("--output")
    parser.add_argument("--operators", nargs="*")
    parser.add_argument("--url", default="http://127.0.0.1:8600")
    args = parser.parse_args()
    try:
        if args.action == "catalog":
            value = operator_catalog(args.operators)
        elif args.action == "json-to-onnx":
            model = build(json.loads(Path(args.input).read_text(encoding="utf-8")), Path(args.output))
            value = {"status": "passed", "output": args.output, "nodes": len(model.graph.node)}
        elif args.action == "onnx-to-json":
            value = load(args.input)
            if args.output:
                Path(args.output).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
                value = {"status": "passed", "output": args.output}
        else:
            import urllib.request
            body = json.load(sys.stdin)
            allowed = {"projects", "settings", "generate", "execute", "detail", "files", "rules"}
            action = body["action"]
            if action not in allowed:
                raise ValueError("Unknown domain action")
            pid = body.get("project_id", "")
            if action in ("generate", "execute", "detail", "files"):
                import re
                if not re.fullmatch(r"[a-f0-9]{32}", pid):
                    raise ValueError("Invalid campaign ID")
            method, path = "GET", "/api/" + action
            payload = body.get("payload")
            if action in ("generate", "execute", "detail", "files"):
                path = "/api/projects/" + pid + ("/" + action if action != "detail" else "")
            if payload is not None or action == "execute":
                method = "POST"
                payload = payload or {}
            if action == "settings" and payload is not None:
                method = "PUT"
            req = urllib.request.Request(args.url.rstrip("/") + path, method=method, data=json.dumps(payload).encode() if payload is not None else None, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as response:
                value = json.load(response)
        print(json.dumps(value, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
