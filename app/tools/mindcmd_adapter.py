"""MindcmdTool：docker 适配器（mgv/qiankunbp-svp:5.0.3.17）。

吸收 mgv2 全部坑位经验：
1. 退出码 0 ≠ 成功（查 [ERROR][ / Invoke ATC failed / 产物缺失）
2. latest_result 软链必须清理（残留导致下次误读）
3. --network=none、容器名唯一、finally 必删
4. 精度判定绝不采信工具自身 CSV——harness 用自己的 ORT golden 比对
"""

from __future__ import annotations

import asyncio
import glob as _glob
import re as _re
import shlex
from collections import deque
from pathlib import Path
from uuid import uuid4

from ..config import load_settings


class ToolError(Exception):
    def __init__(self, status: str, msg: str):
        super().__init__(msg)
        self.status = status  # conversion_rejected/tool_failed/adapter_error/timeout/cancelled


def _find_one(pattern: str) -> Path | None:
    matches = sorted(_glob.glob(pattern))
    return Path(matches[-1]) if matches else None


_ANSI_RE = _re.compile(r"\x1b\[[0-9;]*m")


def _clean_log_line(line: str) -> str:
    """去 ANSI 色码；\\r 进度条只保留最终状态。"""
    line = _ANSI_RE.sub("", line)
    if "\r" in line:
        segs = [s for s in line.split("\r") if s.strip()]
        line = segs[-1] if segs else ""
    return line.rstrip()


_ATC_FAILURE = _re.compile(
    r"\b(?:(?:invoke|run)\s+atc\s+failed|atc\s+(?:conversion|compile)\s+failed)\b", _re.IGNORECASE)
_SIM_FAILURE = _re.compile(
    r"\b(?:funcsim\s+(?:failed\b|error\s*[:：])|failed\s+to\s+(?:execute|invoke|run)\s+funcsim\b)",
    _re.IGNORECASE)


def _oneclick_failure(log: Path, returncode: int) -> ToolError | None:
    tail = deque(maxlen=5)
    errors = deque(maxlen=5)
    simulation_failure = ""
    with log.open(encoding="utf-8", errors="replace") as stream:
        for raw in stream:
            line = _clean_log_line(raw)
            if not line:
                continue
            if _ATC_FAILURE.search(line):
                return ToolError("conversion_rejected", f"ATC 拒绝转换（退出码 {returncode}）: {line[:400]}")
            if not simulation_failure and _SIM_FAILURE.search(line):
                simulation_failure = line[:400]
            if returncode:
                tail.append(line[:400])
                if "error" in line.lower():
                    errors.append(line[:400])
    if simulation_failure:
        return ToolError("simulation_failed", f"仿真失败（退出码 {returncode}）: {simulation_failure}")
    if returncode:
        diagnostic = "\n".join(errors or tail)[-400:]
        return ToolError("tool_failed", f"oneclick 退出码 {returncode}: {diagnostic}")
    return None


def _publish_log_lines(lines: list[bytes], on_log) -> None:
    chunk = []
    size = 0
    for raw in lines:
        line = _clean_log_line(raw.decode("utf-8", "replace"))
        if chunk and size + len(line) > 4000:
            on_log("\n".join(chunk))
            chunk = []
            size = 0
        chunk.append(line)
        size += len(line) + 1
    if chunk:
        on_log("\n".join(chunk))


def validate_image(value: str) -> str:
    import re
    if not isinstance(value, str):
        raise ValueError("请输入 Docker 镜像引用")
    image = value.strip()
    if not re.fullmatch(r"[a-zA-Z0-9\[][a-zA-Z0-9_.:/@\[\]-]{0,511}", image):
        raise ValueError("Docker 镜像引用无效，请填写镜像名、标签或摘要")
    return image


async def docker_output(*args: str) -> str:
    try:
        proc = await asyncio.create_subprocess_exec(
            "docker", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    except FileNotFoundError as exc:
        raise ToolError("environment_error", "验证后端找不到 Docker CLI") from exc
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=12)
    except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        await proc.wait()
        if isinstance(exc, asyncio.CancelledError):
            raise
        raise ToolError("environment_error", "Docker 命令响应超时") from exc
    if proc.returncode:
        raise ToolError("environment_error", stderr.decode("utf-8", "replace").strip()[-400:] or "Docker 命令失败")
    return stdout.decode("utf-8", "replace").strip()


async def resolve_image(image: str) -> str:
    return await docker_output("image", "inspect", "--format", "{{.Id}}", "--", validate_image(image))


_OUTPUT_DESC = _re.compile(r"output desc\[\d+\]\s+name\[([^]]+)\],\s*shape\[([\d,\s]+)\]",
                           _re.IGNORECASE)


def read_simulator_shapes(log: Path) -> dict[str, list[int]]:
    if not log.is_file():
        return {}
    shapes: dict[str, list[int]] = {}
    conflicts: set[str] = set()
    with log.open("r", encoding="utf-8", errors="replace") as stream:
        for line in stream:
            match = _OUTPUT_DESC.search(line)
            if not match:
                continue
            name, dimensions = match.groups()
            values = [int(value) for value in dimensions.split(",") if value.strip()]
            if name in shapes and shapes[name] != values:
                conflicts.add(name)
            shapes[name] = values
    return {name: values for name, values in shapes.items() if name not in conflicts}


class MindcmdTool:
    name = "mindcmd"
    socs = ["Hi3519DV500", "Hi3516DV500"]

    async def compile_and_sim(self, model: Path, input_bins: list[Path],
                              out_dir: Path, soc: str, token=None,
                              on_log=None, *, image: str | None = None) -> dict:
        """oneclick 链：ATC 编译 + GT + funcsim 一次完成。返回产物定位报告。"""
        out_dir.mkdir(parents=True, exist_ok=True)
        in_dir = model.parent
        soc = soc or load_settings()["npu"].get("soc", "Hi3519DV500")

        image = image or load_settings()["npu"]["image"]
        try:
            image_id = await resolve_image(image)
        except (ValueError, ToolError) as exc:
            raise ToolError("environment_error", f"Docker 镜像不可用：{image}。{exc}") from exc

        workspace = out_dir / "workspace"
        workspace.mkdir(parents=True, exist_ok=True)
        copy_list = " ".join(shlex.quote(f"/input/{p.name}") for p in input_bins)
        input_list = shlex.quote(";".join(p.name for p in input_bins))
        model_name = shlex.quote(model.name)
        script = (
            # The 19DV500 MindCmd image uses ~/Ascend although its toolkit is installed under /usr/local.
            "if [ ! -e /root/Ascend ] && [ -d /usr/local/Ascend/ascend-toolkit/svp_latest ]; then"
            " ln -s /usr/local/Ascend /root/Ascend; fi; "
            "mkdir -p /output/run && cp " + shlex.quote(f"/input/{model.name}") + " " + copy_list
            + " /output/run/ && cd /output/run"
            + " && { printf 'MGV_MINDCMD_VERSION '; mindcmd --version 2>/dev/null || true; }"
            + f" && mindcmd oneclick onnx -m {model_name} -i {input_list}"
            + " --input_type=FP32"
            + "; __rc=$?; find /root/MindCmd-WorkSpace -name latest_result"
            " -type l -delete 2>/dev/null; chmod -R a+rwX /root/MindCmd-WorkSpace /output/run"
            " 2>/dev/null; exit $__rc")

        container = "mgv3-" + uuid4().hex[:12]
        argv = [
            "docker", "run", "--name", container, "--network=none",
            "--cpus", "4", "--memory", "8g",
            "--mount", f"type=bind,src={in_dir.resolve()},dst=/input,readonly",
            "--mount", f"type=bind,src={out_dir.resolve()},dst=/output",
            "--mount", f"type=bind,src={workspace.resolve()},dst=/root/MindCmd-WorkSpace",
            "--workdir", "/output", "--entrypoint", "/bin/bash",
            image_id, "-c", script,
        ]
        (out_dir / "argv.json").write_text(
            __import__("json").dumps(argv, ensure_ascii=False, indent=2), "utf-8")
        log_path = out_dir / "oneclick.log"
        timeout_s = 1800
        try:
            with log_path.open("wb") as log, log_path.open("rb") as reader:
                proc = await asyncio.create_subprocess_exec(
                    *argv, stdout=log, stderr=asyncio.subprocess.STDOUT)
                loop = asyncio.get_running_loop()
                deadline = loop.time() + timeout_s
                pending = b""

                def publish(final=False):
                    nonlocal pending
                    if not on_log:
                        return
                    while chunk := reader.read(65536):
                        *lines, pending = (pending + chunk).split(b"\n")
                        _publish_log_lines(lines, on_log)
                        if not final:
                            break
                    if final and pending:
                        _publish_log_lines([pending], on_log)
                        pending = b""

                try:
                    while proc.returncode is None:
                        publish()
                        if token is not None and token.cancelled:
                            raise ToolError("cancelled", "用户取消")
                        if loop.time() >= deadline:
                            raise ToolError("timeout", f"超过 {timeout_s}s")
                        await asyncio.sleep(0.5)
                finally:
                    publish(final=True)
                rc = proc.returncode
        finally:
            await self._rm(container)

        report = {"kind": self.name, "soc": soc, "image": image, "image_id": image_id, "exit_code": rc}
        failure = _oneclick_failure(log_path, rc)
        if failure is not None:
            raise failure

        project = _find_one(str(workspace / "model_*/output/project_*"))
        release_om = (_find_one(str(workspace / "model_*/output/project_*/atc/release/*.om"))
                      if project else None)
        if not project or not release_om:
            raise ToolError("adapter_error", "oneclick 退出 0 但未找到 release om")
        report["om_bytes"] = release_om.stat().st_size
        sim_dumps = sorted((project / "dump" / "funcsim" / "trap").glob("*.bin"))
        if not sim_dumps:
            raise ToolError("adapter_error", "退出 0 但缺少仿真输出 dump")
        debug = project.parent.parent / "bin" / "funcsim_debug.log"
        shapes = read_simulator_shapes(debug)
        report.update({"om_path": str(release_om), "sim_dump": str(sim_dumps[-1]), "sim_dumps": [str(path) for path in sim_dumps],
                       "project_dir": str(project), "sim_output_shapes": shapes,
                       "sim_shape_source": str(debug) if shapes else None})
        return report

    @staticmethod
    async def _rm(container: str):
        try:
            await docker_output("rm", "-f", container)
        except ToolError:
            pass  # The container may never have started.
