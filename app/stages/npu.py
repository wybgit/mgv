"""stage: atc_compile + funcsim — 合并为一次 oneclick docker 调用。

runner 的 CASE_STAGES 中两个 stage 共享同一产物（oneclick 一次产出 om+仿真 dump），
因此 funcsim 从 atc_compile 落盘的报告直接读取，不重复起容器。
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import onnx

from ..core.runner import Case, Job, JobManager
from ..harness.target import target_evidence
from ..tools.mindcmd_adapter import ToolError


def _validate_input_pair(binary: Path) -> None:
    reference = binary.with_suffix(".npy")
    try:
        values = np.load(reference, allow_pickle=False, mmap_mode="r")
        if values.dtype != np.dtype("<f4") or not values.flags.c_contiguous:
            raise ValueError("参考输入须为连续的 FP32 张量")
        if binary.stat().st_size != values.nbytes:
            raise ValueError("BIN 长度与 Golden 张量不一致")
        expected = memoryview(values).cast("B")
        with binary.open("rb") as stream:
            block = 1024 * 1024
            for offset in range(0, len(expected), block):
                if stream.read(block) != expected[offset:offset + block]:
                    raise ValueError("BIN 与 Golden 的 NPY 数值不一致")
    except (OSError, ValueError, TypeError, EOFError) as exc:
        raise ToolError("environment_error", f"输入 {binary.stem} 未满足 MindCmd 输入约定：{exc}") from exc


async def run_atc_compile(mgr: JobManager, job: Job, case: Case) -> dict:
    cdir = mgr.case_dir(job, case)
    odir = cdir / "onnx_build"
    model = odir / "model.onnx"
    if not model.exists():
        raise FileNotFoundError("model.onnx 不存在（前置 stage 未跑）")
    graph = onnx.load(model, load_external_data=False).graph
    initializers = {item.name for item in graph.initializer}
    initializers.update(item.values.name for item in graph.sparse_initializer)
    inputs = [value for value in graph.input if value.name not in initializers]
    for value in inputs:
        if value.type.tensor_type.elem_type != onnx.TensorProto.FLOAT:
            raise ToolError("environment_error", f"输入 {value.name} 不是 FP32，当前 MindCmd 一键流程仅传递 FP32 输入")
    input_bins = [odir / "input" / f"{value.name}.bin" for value in inputs]
    if not input_bins or not all(path.is_file() for path in input_bins):
        raise FileNotFoundError("输入 calib bin 不存在")
    for binary in input_bins:
        _validate_input_pair(binary)

    ndir = cdir / "npu"
    ndir.mkdir(parents=True, exist_ok=True)
    tool = mgr.tool
    # docker 输入挂载目录：模型 + 全部输入 bin 同目录（flat 拷贝）。
    # 每次强制刷新——重跑时 onnx_build 可能产出新模型，残留旧包会导致 ATC 编译错配
    mount_dir = ndir / "input_pkg"
    if mount_dir.exists():
        import shutil
        shutil.rmtree(mount_dir)
    mount_dir.mkdir(parents=True, exist_ok=True)
    import shutil
    shutil.copy2(model, mount_dir / "model.onnx")
    for b in input_bins:
        shutil.copy2(b, mount_dir / b.name)

    def on_log(line: str):
        mgr.store.emit(job.job_id, "stage.log",
                       {"line": line, "level": "info"},
                       case_id=case.case_id, stage="atc_compile")

    requested = job.options.get("soc", "Hi3519DV500")
    enforce_target = bool(job.options.get("harness") or job.options.get("strict_soc"))

    def attest():
        evidence = target_evidence(ndir / "oneclick.log", requested)
        (ndir / "target.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2), "utf-8")
        return evidence

    def require_match(evidence):
        if enforce_target and evidence["target_attestation"] != "match":
            actual = ", ".join(evidence["observed_targets"]) or "日志未记录"
            raise ToolError("environment_error", f"ATC 实际目标与配置不符或无法核验：要求 {requested}，实际 {actual}")

    try:
        report = await tool.compile_and_sim(
            mount_dir / "model.onnx", input_bins, ndir,
            soc=requested, token=job.token, on_log=on_log,
            image=job.options.get("docker_image_id") or job.options.get("docker_image"))
    except ToolError as exc:
        case.last_error = ""
        evidence = attest()
        if exc.status != "environment_error":
            require_match(evidence)
        raise
    evidence = attest()
    report.update(evidence)
    report["image"] = job.options.get("docker_image") or report.get("image")
    (ndir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    require_match(evidence)
    case.npu_report = report
    return {"om_kb": round(report["om_bytes"] / 1024, 1),
            "soc": report["soc"], "image": report.get("image"),
            "image_id": report.get("image_id"), **evidence}


async def run_funcsim(mgr: JobManager, job: Job, case: Case) -> dict:
    """funcsim 产物已由 oneclick 产生，此处只做读取与形状摘要。"""
    report = getattr(case, "npu_report", None)
    if report is None:
        p = mgr.case_dir(job, case) / "npu" / "report.json"
        if p.exists():
            report = json.loads(p.read_text("utf-8"))
        else:
            raise FileNotFoundError("npu report 不存在（atc_compile 未跑）")
    sim = Path(report["sim_dump"])
    arr = np.fromfile(sim, dtype=np.float32)
    return {"sim_dump": sim.name, "values": int(arr.size),
            "absmax": float(np.abs(arr).max()) if arr.size else 0.0}
