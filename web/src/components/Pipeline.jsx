/** PipelineBar: job 级 plan→analyze 分段导航条; MiniPipeline: case 级紧凑 stage 条. */

export const STAGE_LABEL = {
  plan: "拆解", generate: "生成", ir_check: "IR校验", onnx_build: "生成 ONNX",
  golden: "golden", atc_compile: "模型转换", funcsim: "仿真", compare: "比对", analyze: "归因",
};

export const RUN_STATUS_LABEL = {
  passed: "通过", failed: "失败", running: "执行中", pending: "等待", skipped: "未启用",
  blocked: "前序阶段失败", cancelled: "已取消", interrupted: "已中断",
};

export function aggStatus(status) {
  switch (status) {
    case "passed": return "passed";
    case "failed": return "failed";
    case "running": return "running";
    case "skipped": return "skipped";
    case "blocked": return "blocked";
    case "cancelled": return "cancelled";
    case "interrupted": return "interrupted";
    default: return "pending";
  }
}

const STAGE_OPTION = {
  generate: "do_convert", ir_check: "do_convert", onnx_build: "do_convert",
  golden: "do_golden", atc_compile: "do_atc", funcsim: "do_funcsim", compare: "do_funcsim",
};

export function stageEnabled(stage, options) {
  return !(options?.model_source && ["generate", "ir_check"].includes(stage))
    && options?.[STAGE_OPTION[stage]] !== false
    && (stage !== "compare" || options?.do_golden !== false);
}

export function caseStageStatus(stages, stageList, index, options) {
  const stage = stageList[index];
  if (!stageEnabled(stage, options)) return "skipped";
  if (stages?.[stage]?.status) return stages[stage].status;
  return stageList.slice(0, index).some((before) => stages?.[before]?.status === "failed")
    ? "blocked" : "pending";
}

export function MiniPipeline({ stages, stageList, options, onSelect, selected }) {
  return (
    <div class="mini-pipeline">
      {stageList.map((s, index) => {
        const info = stages?.[s];
        const st = caseStageStatus(stages, stageList, index, options);
        const title = STAGE_LABEL[s] + " · " + (RUN_STATUS_LABEL[st] || st) + (info?.error ? " — " + info.error : "");
        if (onSelect) return (
          <button type="button" key={s} class={"mini-step " + aggStatus(st)} title={title}
            aria-pressed={selected === s} onClick={() => onSelect(s)}>
            <span class="mini-dot" />{STAGE_LABEL[s]}
          </button>
        );
        return (
          <span key={s} class={`mini-step ${aggStatus(st)}`}
            title={title}>
            <span class="mini-dot" />
            <span class="mini-name">{STAGE_LABEL[s]}</span>
          </span>
        );
      })}
    </div>
  );
}

export function PipelineBar({ planStatus, analyzeStatus, cases, stageList, options }) {
  // Aggregate the per-case stages between planning and analysis.
  const agg = {};
  for (const s of stageList) {
    const cnt = { passed: 0, failed: 0, running: 0, other: 0 };
    for (const c of cases) {
      const st = c.stages[s]?.status;
      if (st === "passed") cnt.passed++;
      else if (st === "failed") cnt.failed++;
      else if (st === "running") cnt.running++;
      else cnt.other++;
    }
    agg[s] = cnt;
  }
  const segState = (s) => {
    if (!stageEnabled(s, options)) return "skipped";
    const a = agg[s];
    if (a.failed) return "failed";
    if (a.running) return "running";
    if (cases.length && a.passed === cases.length) return "passed";
    return "pending";
  };
  const stateText = (s) => {
    if (!stageEnabled(s, options)) return "已跳过";
    const a = agg[s];
    if (!cases.length) return "待拆解";
    if (a.failed) return `${a.failed}/${cases.length} 失败`;
    if (a.running) return `${a.running} 运行中`;
    if (a.passed === cases.length) return `${a.passed}/${cases.length} 通过`;
    return `${a.passed}/${cases.length} 完成`;
  };
  const finalStatus = (status) => ({
    passed: "完成", running: "进行中", failed: "失败", cancelled: "已取消", interrupted: "已中断",
  })[status] || "等待";
  const stages = [
    { id: "plan", status: aggStatus(planStatus), text: finalStatus(planStatus) },
    ...stageList.map((id) => ({ id, status: aggStatus(segState(id)), text: stateText(id) })),
    { id: "analyze", status: !options?.do_analyze && analyzeStatus === "pending" ? "skipped" : aggStatus(analyzeStatus),
      text: !options?.do_analyze && analyzeStatus === "pending" ? "未启用" : finalStatus(analyzeStatus) },
  ];
  return (
    <ol class="pipeline-status" aria-label="任务流水线">
      {stages.map(({ id, status, text }) => (
        <li key={id} class={"pipeline-stage " + status}>
          <strong>{STAGE_LABEL[id]}</strong>
          <span>{text}</span>
        </li>
      ))}
    </ol>
  );
}
