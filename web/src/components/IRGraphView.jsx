import { useState } from "preact/hooks";
import { GraphPane } from "./GraphPane.jsx";

export function IRGraphView({ jobId, caseId, attempt }) {
  const [detail, setDetail] = useState(false);
  const url = '/api/jobs/' + jobId + '/cases/' + caseId + '/graph?attempt=' + attempt;
  const mode = detail ? "" : "&compact=true";
  return (
    <GraphPane title="IR 计算图" svgUrl={url + "&format=svg" + mode}
      dotUrl={url + "&format=dot" + mode} openUrl={url + "&format=svg"} compact
      controls={<button class="btn tiny" aria-pressed={detail} onClick={() => setDetail(!detail)}>
        {detail ? "简图" : "显示参数与形状"}
      </button>} />
  );
}
