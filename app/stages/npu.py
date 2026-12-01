"""stage: atc_compile + funcsim — 合并为一次 oneclick docker 调用。

runner 的 CASE_STAGES 中两个 stage 共享同一产物（oneclick 一次产出 om+仿真 dump），
因此 funcsim 从 atc_compile 落盘的报告直接读取，不重复起容器。
"""

from __future__ import annotations

import json
from pathlib import Path

import onnx

from ..core.runner import Case, Job, JobManager
from ..tools.mindcmd_adapter import MindcmdTool, ToolError


async def run_atc_compile(mgr: JobManager, job: Job, case: Case) -> dict:
    cdir = mgr.case_dir(job, case)
    odir = cdir / "onnx_build"
    model = odir / "model.onnx"
    if not model.exists():
        raise FileNotFoundError("model.onnx 不存在（前置 stage 未跑）")
    model_inputs = onnx.load(model, load_external_data=False).graph.input
    input_bins = [odir / "input" / f"{value.name}.bin" for value in model_inputs]
    if not input_bins or not all(path.is_file() for path in input_bins):
        raise FileNotFoundError("输入 calib bin 不存在")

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

    try:
        report = await tool.compile_and_sim(
            mount_dir / "model.onnx", input_bins, ndir,
            soc=job.options.get("soc", "Hi3519DV500"),
            token=job.token, on_log=on_log, image=job.options.get("docker_image"))
    except ToolError as e:
        # suspected_defect 语义：合法 ONNX 被 ATC 拒绝 = 工具链问题现场
        case.last_error = ""
        raise
    (ndir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                      "utf-8")
    case.npu_report = report
    return {"om_kb": round(report["om_bytes"] / 1024, 1),
            "soc": report["soc"], "image": report.get("image"),
            "image_id": report.get("image_id")}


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
    import numpy as np
    arr = np.fromfile(sim, dtype=np.float32)
    return {"sim_dump": sim.name, "values": int(arr.size),
            "absmax": float(np.abs(arr).max()) if arr.size else 0.0}
