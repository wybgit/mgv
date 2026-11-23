"""Explicit real-tool smoke check; not run by pytest and never mocks conversion.

Use a new output directory for every run. --analyze is opt-in and only reads
credentials from the environment; neither the key nor headers are persisted.
"""
import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import urllib.request
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import onnx
from harness.analysis import analyze
from harness.dsl import build
from harness.models import prepare_inputs
from harness.plugins import run_tool
from harness.service import DEFAULTS, llm

OFFICIAL_URL = "https://hispark-obs.obs.cn-east-3.myhuaweicloud.com/SVP_NNN_PC_V1.0.6.0.tgz"
EXPECTED_PACKAGE_SHA256 = "bc299b05b20b583f50ad8695502f7f1e30b4cdbd4635b0ba63e19849b071b314"


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")


def command(argv, timeout=30):
    result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    return {"argv": argv, "exit_code": result.returncode,
            "stdout": result.stdout, "stderr": result.stderr}


def historical_fingerprints(folders):
    return {str(folder.resolve()): {name: sha256(folder / name)
            for name in ("result.json", "model.onnx", "atc/model.om", "atc/atc.log")
            if (folder / name).is_file()} for folder in folders}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    parser.add_argument("--image", default="mgv/ss928-atc:1.0.6.0")
    parser.add_argument("--package", type=Path, help="Reuse and verify the official cached PC package")
    parser.add_argument("--previous-run", type=Path, action="append", default=[],
                        help="Read-only fingerprints prove historical artifacts were retained")
    parser.add_argument("--analyze", action="store_true", help="Call the real configured Intern API after ATC")
    args = parser.parse_args()
    folder = Path(args.output).resolve()
    folder.mkdir(parents=True, exist_ok=False)
    run_id = uuid4().hex
    run = {"run_id": run_id, "started_at": timestamp(), "output": str(folder),
           "analysis_requested": args.analyze, "simulation": "not_run", "accuracy": "not_run"}
    previous = historical_fingerprints(args.previous_run)
    save(folder / "historical-before.json", previous)

    if args.package:
        package = args.package.resolve()
        info = {"source_url": OFFICIAL_URL, "path": str(package), "bytes": package.stat().st_size,
                "sha256": sha256(package), "retrieval": "reused_existing_official_cache",
                "verified_at": timestamp()}
        info["sha256_matches_expected"] = info["sha256"] == EXPECTED_PACKAGE_SHA256
        try:
            with urllib.request.urlopen(urllib.request.Request(OFFICIAL_URL, method="HEAD"), timeout=30) as response:
                info["official_head"] = {"status": response.status,
                    "content_length": response.headers.get("Content-Length"),
                    "etag": response.headers.get("ETag")}
        except Exception as exc:
            info["official_head_error"] = type(exc).__name__
        save(folder / "package.json", info)
        if not info["sha256_matches_expected"]:
            raise ValueError("Official package hash mismatch; no conversion was started")

    inspect = subprocess.run(["docker", "image", "inspect", args.image], capture_output=True, text=True, timeout=30)
    if inspect.returncode:
        raise RuntimeError("Configured Docker image is unavailable")
    image = json.loads(inspect.stdout)[0]
    image_id = image["Id"]
    environment = {"recorded_at": timestamp(), "python": sys.version,
        "platform": platform.platform(), "wsl_distribution": os.environ.get("WSL_DISTRO_NAME"),
        "docker": command(["docker", "version", "--format", "{{.Client.Version}} {{.Server.Version}}"]),
        "image": {"reference": args.image, "id": image_id, "repo_digests": image.get("RepoDigests", []),
                  "architecture": image["Architecture"], "os": image["Os"],
                  "tool_labels": {key: value for key, value in image.get("Config", {}).get("Labels", {}).items()
                                  if key.startswith("org.mgv.")}},
        "atc_version": command(["docker", "run", "--rm", "--network=none", image_id, "atc", "--version"]),
        "container_os": command(["docker", "run", "--rm", "--network=none", image_id, "cat", "/etc/os-release"]),
        "base_note": "Local development image reuses the existing Debian12 backend base; this is not vendor Ubuntu18 validation."}
    save(folder / "environment.json", environment)

    source = Path(__file__).resolve().parent.parent / "examples/conv_relu.json"
    shutil.copyfile(source, folder / "source-dsl.json")
    ir = json.loads((folder / "source-dsl.json").read_text(encoding="utf-8"))
    run["dsl"] = {"source": str(source), "copy": "source-dsl.json", "sha256": sha256(folder / "source-dsl.json")}
    build(ir, folder / "model.onnx")
    model = onnx.load(str(folder / "model.onnx"))
    onnx.checker.check_model(model, full_check=True)
    save(folder / "onnx-check.json", {"status": "passed", "opsets": [{"domain": x.domain, "version": x.version} for x in model.opset_import],
        "model_sha256": sha256(folder / "model.onnx"), "nodes": [x.op_type for x in model.graph.node]})
    feed = prepare_inputs(folder / "model.onnx", folder, ir=ir)
    manifest = json.loads((folder / "input-manifest.json").read_text(encoding="utf-8"))
    checks = [{"file": x["file"], "shape": x["shape"], "dtype": x["dtype"],
               "expected_bytes": math.prod(x["shape"]) * 4,
               "actual_bytes": (folder / x["file"]).stat().st_size,
               "sha256": sha256(folder / x["file"])} for x in manifest["inputs"]]
    assert all(x["dtype"] == "float32" and x["expected_bytes"] == x["actual_bytes"] for x in checks)
    save(folder / "input-check.json", {"status": "passed", "inputs": checks})
    tool = {"id": "ss928-svp", "kind": "docker_atc", "image": image_id,
            "tool_version": "SVP_NNN_PC1.0.6.0/CANN6.10.T01.030.B600", "timeout": 180, "enabled": True, "threshold": .95}
    result = run_tool(tool, folder / "model.onnx", folder / "atc", feed, {})
    save(folder / "result.json", result)
    if (folder / "atc/model.om").is_file():
        run["om"] = {"bytes": (folder / "atc/model.om").stat().st_size,
                     "sha256": sha256(folder / "atc/model.om")}
    if result.get("argv"):
        container = result["argv"][result["argv"].index("--name") + 1]
        check = command(["docker", "ps", "-a", "--filter", f"name=^{container}$", "--format", "{{.ID}}"])
        save(folder / "cleanup-check.json", {"container": container, "adapter_exit_code": result.get("cleanup_exit_code"),
             "query": check, "container_absent": check["exit_code"] == 0 and not check["stdout"].strip()})

    if args.analyze:
        config = copy.deepcopy(DEFAULTS)
        config["mode"] = "llm"
        received = False
        call_status = {"started_at": timestamp(), "endpoint": config["llm"]["base_url"],
            "requested_model": config["llm"]["model"], "credentials_present": bool(os.environ.get("INTERN_API_KEY")),
            "attempted": False}
        def call(config, system, payload, output, tag):
            nonlocal received
            call_status["attempted"] = True
            value = llm(config, system, payload, output, tag)
            received = True
            return value
        analysis = analyze(config, {"id": run_id, "title": "本日 Conv+Relu SS928 ATC 最小转换",
            "status": "completed", "results": [result]}, folder, call)
        save(folder / "analysis.json", analysis)
        call_status.update(finished_at=timestamp(), json_response_received=received,
                           validated_analysis=analysis.get("source") == "llm",
                           source=analysis.get("source"), bug_assessment=analysis.get("bug_assessment"))
        if analysis.get("analysis_error"):
            call_status["analysis_error"] = analysis["analysis_error"]
        save(folder / "analysis-call-status.json", call_status)
        run["analysis"] = {"source": analysis.get("source"), "bug_assessment": analysis.get("bug_assessment"),
                           "evidence_count": len(analysis.get("evidence", []))}

    after = historical_fingerprints(args.previous_run)
    save(folder / "historical-after.json", {"fingerprints": after, "unchanged": after == previous})
    run.update(finished_at=timestamp(), conversion_status=result["status"], historical_unchanged=after == previous)
    save(folder / "run.json", run)
    save(folder / "artifact-manifest.json", {str(path.relative_to(folder)): {"bytes": path.stat().st_size, "sha256": sha256(path)}
         for path in sorted(folder.rglob("*")) if path.is_file()})
    print(json.dumps({"output": str(folder), "run_id": run_id, "conversion_status": result["status"],
        "atc_exit_code": next((x["exit_code"] for x in result.get("stages", []) if x["name"] == "atc"), None),
        "om": run.get("om"), "analysis": run.get("analysis"), "historical_unchanged": after == previous,
        "simulation": result["simulation"], "accuracy": result["accuracy"]}, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "conversion_passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
