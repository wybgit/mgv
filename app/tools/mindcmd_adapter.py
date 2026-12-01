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
import shlex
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


def _last_error(text: str, n: int = 400) -> str:
    lines = [l for l in text.splitlines()
             if "error" in l.lower() or "ERROR" in l]
    tail = lines[-5:] if lines else text.splitlines()[-5:]
    return "\n".join(tail)[:n]


import re as _re
_ANSI_RE = _re.compile(r"\x1b\[[0-9;]*m")


def _clean_log_line(line: str) -> str:
    """去 ANSI 色码；\\r 进度条只保留最终状态。"""
    line = _ANSI_RE.sub("", line)
    if "\r" in line:
        segs = [s for s in line.split("\r") if s.strip()]
        line = segs[-1] if segs else ""
    return line.rstrip()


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


class MindcmdTool:
    name = "mindcmd"
    socs = ["Hi3519DV500", "Hi3516DV500"]

    def __init__(self):
        self.image = load_settings()["npu"]["image"]

    async def compile_and_sim(self, model: Path, input_bins: list[Path],
                              out_dir: Path, soc: str, token=None,
                              on_log=None) -> dict:
        """oneclick 链：ATC 编译 + GT + funcsim 一次完成。返回产物定位报告。"""
        out_dir.mkdir(parents=True, exist_ok=True)
        in_dir = model.parent
        soc = soc or load_settings()["npu"].get("soc", "Hi3519DV500")

        inspect = await asyncio.create_subprocess_exec(
            "docker", "image", "inspect", self.image,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        if await inspect.wait() != 0:
            raise ToolError("environment_error", f"Docker 镜像不可用: {self.image}")

        workspace = out_dir / "workspace"
        workspace.mkdir(parents=True, exist_ok=True)
        copy_list = " ".join(shlex.quote(f"/input/{p.name}") for p in input_bins)
        input_list = ";".join(p.name for p in input_bins)
        script = (
            "mkdir -p /output/run && cp /input/" + model.name + " " + copy_list
            + " /output/run/ && cd /output/run"
            + f" && mindcmd oneclick onnx -m {model.name} -i '{input_list}'"
            + " --input_type=FP32"
            + "; __rc=$?; find /root/MindCmd-WorkSpace -name latest_result"
            " -type l -delete 2>/dev/null; chmod -R a+rwX /root/MindCmd-WorkSpace"
            " 2>/dev/null; exit $__rc")

        container = "mgv3-" + uuid4().hex[:12]
        argv = [
            "docker", "run", "--name", container, "--network=none",
            "--cpus", "4", "--memory", "8g",
            "--mount", f"type=bind,src={in_dir.resolve()},dst=/input,readonly",
            "--mount", f"type=bind,src={out_dir.resolve()},dst=/output",
            "--mount", f"type=bind,src={workspace.resolve()},dst=/root/MindCmd-WorkSpace",
            "--workdir", "/output", "--entrypoint", "/bin/bash",
            self.image, "-c", script,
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

        report = {"kind": self.name, "soc": soc, "image": self.image, "exit_code": rc}
        if rc != 0:
            text = log_path.read_text("utf-8", "replace")
            if ("[ERROR][" in text or "Invoke ATC failed" in text
                    or ("ATC" in text and "failed" in text.lower())):
                raise ToolError("conversion_rejected",
                                f"ATC 拒绝转换（退出码 {rc}）: " + _last_error(text))
            raise ToolError("tool_failed", f"oneclick 退出码 {rc}: " + _last_error(text))

        project = _find_one(str(workspace / "model_*/output/project_*"))
        release_om = (_find_one(str(workspace / "model_*/output/project_*/atc/release/*.om"))
                      if project else None)
        if not project or not release_om:
            raise ToolError("adapter_error", "oneclick 退出 0 但未找到 release om")
        report["om_bytes"] = release_om.stat().st_size
        sim_dump = _find_one(f"{_glob.escape(str(project))}/dump/funcsim/trap/*.bin")
        if not sim_dump:
            raise ToolError("adapter_error", "退出 0 但缺少仿真输出 dump")
        report.update({"om_path": str(release_om), "sim_dump": str(sim_dump),
                        "project_dir": str(project)})
        return report

    @staticmethod
    async def _rm(container: str):
        try:
            await asyncio.create_subprocess_exec(
                "docker", "rm", "-f", container,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        except OSError:
            pass
