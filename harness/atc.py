"""SS928 SVP_NNN ATC-only Docker adapter; no implicit simulation."""
import json
import subprocess
import time
from uuid import uuid4


def run_atc(tool, model, folder):
    started = time.monotonic()
    report = {"tool": tool["id"], "kind": "docker_atc", "status": "running", "accuracy": "not_run", "simulation": "not_run", "stages": [], "tool_version": tool.get("tool_version", "unknown"), "soc_version": tool.get("soc_version", "SS928V100")}
    container = "mgv-" + uuid4().hex
    created = False
    try:
        image = tool.get("image", "")
        if not image:
            report["status"] = "not_configured"
            return report
        inspect = subprocess.run(["docker", "image", "inspect", image], capture_output=True, timeout=20)
        if inspect.returncode:
            (folder / "preflight.log").write_bytes(inspect.stderr)
            report["status"] = "environment_error"
            report["error"] = "Docker 镜像不可用，未自动拉取或替换"
            return report
        image_info = json.loads(inspect.stdout)[0]
        report["image_id"] = image_info["Id"]
        report["image_reference"] = image
        manifest = json.loads((model.parent / "input-manifest.json").read_text(encoding="utf-8"))
        inputs = manifest["inputs"]
        if len(inputs) != 1:
            report["status"] = "adapter_unsupported"
            report["error"] = "首个ATC适配器尚未验证多输入校准格式，保留模型，不能归类编译器bug"
            return report
        input_shape = ";".join(x["name"] + ":" + ",".join(map(str, x["shape"])) for x in inputs)
        reserved = ("--model", "--output", "--om", "--framework", "--input_shape", "--image_list", "--soc_version")
        if any(arg.split("=")[0] in reserved for arg in tool.get("extra_args", [])):
            raise ValueError("extra_args不得覆盖适配器拥有的参数")
        if inputs[0]["dtype"] != "float32":
            report["status"] = "adapter_unsupported"
            report["error"] = "首版ATC校准接口只实测FP32输入，未静默转换dtype"
            return report
        args = ["--framework=5", "--model=/input/" + model.name, "--input_shape=" + input_shape, "--output=/output/model", "--image_list=/input/" + inputs[0]["file"], "--soc_version=" + report["soc_version"]] + tool.get("extra_args", [])
        setup = tool.get("setup_script", "")
        argv = ["docker", "run", "--name", container, "--network=none", "--cpus", str(tool.get("cpus", 4)), "--memory", str(tool.get("memory", "4g")), "--mount", f"type=bind,src={model.parent.resolve()},dst=/input,readonly", "--mount", f"type=bind,src={folder.resolve()},dst=/output", "--workdir", "/output", report["image_id"], "bash", "-c", 'if [ -n "$1" ]; then source "$1"; fi; shift; exec atc "$@"', "--", setup] + args
        report["argv"] = argv
        # Separate file keeps complete output; analyst receives a bounded, redacted excerpt.
        created = True
        with (folder / "atc.log").open("wb") as log:
            try:
                result = subprocess.run(argv, stdout=log, stderr=subprocess.STDOUT, timeout=tool.get("timeout", 1200), shell=False)
                report["stages"].append({"name": "atc", "exit_code": result.returncode})
                if result.returncode:
                    report["status"] = "tool_crash" if result.returncode in (-11, 139, 134) else ("environment_error" if result.returncode in (125, 126, 127) else "conversion_rejected")
                elif not (folder / "model.om").is_file() or (folder / "model.om").stat().st_size == 0:
                    report["status"] = "adapter_error"
                    report["error"] = "ATC退出0但未生成非空model.om"
                else:
                    report["status"] = "conversion_passed"
                    report["om_bytes"] = (folder / "model.om").stat().st_size
            except subprocess.TimeoutExpired:
                report["status"] = "timeout"
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        report["status"] = "environment_error"
        report["error"] = str(exc)
    finally:
        if created:
            # Only the unique container owned by this run is removed, including on timeout.
            try:
                cleanup = subprocess.run(["docker", "rm", "-f", container], capture_output=True, timeout=20)
                report["cleanup_exit_code"] = cleanup.returncode
            except (OSError, subprocess.SubprocessError):
                report["cleanup_warning"] = "请检查该task拥有的容器: " + container
        report["seconds"] = round(time.monotonic() - started, 3)
    return report
