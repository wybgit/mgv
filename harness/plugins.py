"""Independent validation tools. Command plugins consume the same immutable model."""
import subprocess
import time
from pathlib import Path
import numpy as np
from .models import session


def compare(expected, actual, threshold):
    if set(expected) != set(actual):
        raise ValueError("输出名称集合不匹配，必须映射全部输出")
    reports = []
    for name, ref in expected.items():
        out = actual[name]
        if ref.shape != out.shape:
            raise ValueError(f"输出 {name} shape 不匹配")
        if ref.size == 0 or not np.isfinite(ref).all() or not np.isfinite(out).all():
            raise ValueError("输出为空或包含 NaN/Inf")
        a, b = ref.astype(np.float64).ravel(), out.astype(np.float64).ravel()
        na, nb = np.linalg.norm(a), np.linalg.norm(b)
        cosine = float(np.clip(np.dot(a / na, b / nb), -1, 1)) if na and nb else (1.0 if np.array_equal(a, b) else 0.0)
        diff = np.abs(a - b)
        reports.append({"output": name, "cosine": cosine, "passed": cosine >= threshold, "max_abs": float(diff.max()), "mean_abs": float(diff.mean()), "p95_abs": float(np.percentile(diff, 95)), "p99_abs": float(np.percentile(diff, 99)), "top5": [{"index": int(i), "expected": float(a[i]), "actual": float(b[i]), "abs": float(diff[i])} for i in np.argsort(diff)[-5:][::-1]]})
    return {"passed": all(x["passed"] for x in reports), "threshold": threshold, "outputs": reports}


def run_tool(tool, model, folder, feed, expected):
    folder.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    report = {"tool": tool["id"], "kind": tool["kind"], "status": "running", "stages": []}
    try:
        if tool["kind"] == "docker_atc":
            from .atc import run_atc
            return run_atc(tool, model, folder)
        elif tool["kind"] == "reference":
            sess = session(model)
            actual = dict(zip([x.name for x in sess.get_outputs()], sess.run(None, feed)))
            np.savez(folder / "outputs.npz", **actual)
            report["notice"] = "ORT 回环仅验证 harness，不代表 NPU 转换或精度通过"
        elif tool["kind"] == "command":
            commands = tool.get("commands", [])
            if not commands:
                report["status"] = "not_configured"
                return report
            args_map = {"model": str(model.resolve()), "inputs": str((folder.parent / "inputs.npz").resolve()), "workdir": str(folder.resolve()), "outputs": str((folder / "outputs.npz").resolve())}
            for stage in commands:
                argv = [arg.format_map(args_map) for arg in stage["argv"]]
                try:
                    proc = subprocess.run(argv, cwd=folder, capture_output=True, timeout=tool.get("timeout", 1200), shell=False)
                    log = proc.stdout + b"\n" + proc.stderr
                    (folder / f"stage-{len(report['stages'])}.log").write_bytes(log)
                    report["stages"].append({"name": stage["name"], "exit_code": proc.returncode})
                    if proc.returncode:
                        report["status"] = "tool_failed"
                        return report
                except subprocess.TimeoutExpired as exc:
                    (folder / f"stage-{len(report['stages'])}.log").write_bytes((exc.stdout or b"") + (exc.stderr or b""))
                    report["status"] = "timeout"
                    return report
            if not tool.get("compare", True):
                report["status"] = "conversion_passed"
                report["notice"] = "仅转换完成，未进行精度验证"
                return report
            with np.load(folder / "outputs.npz", allow_pickle=False) as outputs:
                actual = {name: outputs[name] for name in outputs.files}
        else:
            raise ValueError("未知工具种类")
        report["comparison"] = compare(expected, actual, tool["threshold"])
        report["status"] = "passed" if report["comparison"]["passed"] else "accuracy_failed"
    except Exception as exc:
        report["status"] = "execution_error"
        report["error"] = str(exc)
    finally:
        report["seconds"] = round(time.monotonic() - started, 3)
    return report
