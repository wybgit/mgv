"""Explicit real-tool smoke check; not run by pytest, never mocks conversion."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from harness.dsl import build
from harness.models import prepare_inputs
from harness.plugins import run_tool

parser = argparse.ArgumentParser()
parser.add_argument("--output", required=True)
parser.add_argument("--image", default="mgv/ss928-atc:1.0.6.0")
args = parser.parse_args()
folder = Path(args.output).resolve()
folder.mkdir(parents=True, exist_ok=False)
ir = json.loads((Path(__file__).resolve().parent.parent / "examples/conv_relu.json").read_text(encoding="utf-8"))
build(ir, folder / "model.onnx")
feed = prepare_inputs(folder / "model.onnx", folder, ir=ir)
tool = {"id": "ss928-svp", "kind": "docker_atc", "image": args.image, "tool_version": "SVP_NNN_PC1.0.6.0/CANN6.10.T01.030.B600", "timeout": 180, "enabled": True, "threshold": .95}
result = run_tool(tool, folder / "model.onnx", folder / "atc", feed, {})
(folder / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
print(json.dumps(result, ensure_ascii=False, indent=2))
raise SystemExit(0 if result["status"] == "conversion_passed" else 1)
