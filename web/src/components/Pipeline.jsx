/** PipelineBar: job 级 plan→analyze 分段导航条; MiniPipeline: case 级紧凑 stage 条. */

export const STAGE_LABEL = {
  plan: "拆解", generate: "生成", ir_check: "IR校验", onnx_build: "转ONNX",
  golden: "golden", atc_compile: "ATC编译", funcsim: "仿真", compare: "比对", analyze: "归因",
};

export function aggStatus(status) {
  switch (status) {
    case "passed": return "passed";
    case "failed": return "failed";
    case "running": return "running";
    case "skipped": return "skipped";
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
  return options?.[STAGE_OPTION[stage]] !== false
    && (stage !== "compare" || options?.do_golden !== false);
}

export function MiniPipeline({ stages, stageList, options, onSelect, selected }) {
  return (
    <div class="mini-pipeline">
      {stageList.map((s) => {
        const info = stages[s];
        const st = stageEnabled(s, options) ? info?.status || "pending" : "skipped";
        const title = STAGE_LABEL[s] + " · " + st + (info?.error ? " — " + info.error : "");
        if (onSelect) return (
          <button type="button" key={s} class={"mini-step " + aggStatus(st)} title={title}
            aria-pressed={selected === s} onClick={() => onSelect(s)}>
            <span class="mini-dot" />{STAGE_LABEL[s]}
          </button>
        );
        return (
          <span key={s} class={`mini-step ${aggStatus(st)}`}
            title={`${STAGE_LABEL[s]}: ${st}${info?.error ? " — " + info.error : ""}`}>
            <span class="mini-dot" />
            <span class="mini-name">{STAGE_LABEL[s]}</span>
          </span>
        );
      })}
    </div>
  );
}

export function PipelineBar({ planStatus, analyzeStatus, cases, stageList, options }) {
  // job 级分段导航：plan | 各 stage 聚合 | analyze（mgv1 stage-nav 风格）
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
  return (
    <div class="stage-nav">
      <button type="button" class={aggStatus(planStatus)} title={`任务拆解: ${planStatus}`}>
        <span class="no">PLAN</span>
        <span class="name">{STAGE_LABEL.plan}</span>
        <span class="state">{planStatus === "passed" ? "完成" : planStatus === "running" ? "进行中" : planStatus === "failed" ? "失败" : planStatus === "cancelled" ? "已取消" : planStatus === "interrupted" ? "已中断" : "等待"}</span>
      </button>
      {stageList.map((s) => (
        <button type="button" key={s} class={aggStatus(segState(s))} title={`${STAGE_LABEL[s]}: ${stateText(s)}`}>
          <span class="no">{s}</span>
          <span class="name">{STAGE_LABEL[s]}</span>
          <span class="state">{stateText(s)}</span>
        </button>
      ))}
      <button type="button" class={aggStatus(analyzeStatus)} title={`AI 归因: ${analyzeStatus}`}>
        <span class="no">AI</span>
        <span class="name">{STAGE_LABEL.analyze}</span>
        <span class="state">{analyzeStatus === "passed" ? "完成" : analyzeStatus === "running" ? "进行中" : analyzeStatus === "failed" ? "失败" : analyzeStatus === "cancelled" ? "已取消" : analyzeStatus === "interrupted" ? "已中断" : "等待"}</span>
      </button>
    </div>
  );
}
