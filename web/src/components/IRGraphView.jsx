import { useState } from "preact/hooks";
import { GraphPane } from "./GraphPane.jsx";

export function IRGraphView({ jobId, caseId, attempt, model = "ir" }) {
  const [detail, setDetail] = useState(model === "onnx");
  const url = '/api/jobs/' + jobId + '/cases/' + caseId + '/graph?attempt=' + attempt + "&model=" + model;
  const mode = detail ? "" : "&compact=true";
  return (
    <GraphPane title={model === "onnx" ? "ONNX 结构快照" : "IR 计算图"} svgUrl={url + "&format=svg" + mode}
      dotUrl={model === "onnx" ? undefined : url + "&format=dot" + mode} openUrl={url + "&format=svg"} compact
      controls={<button class="btn tiny" aria-pressed={detail} onClick={() => setDetail(!detail)}>
        {detail ? "简图" : model === "onnx" ? "显示节点形状" : "显示参数与形状"}
      </button>} />
  );
}
