import { useEffect, useState } from "preact/hooks";
import { route } from "../store/router.jsx";

export function ProjectAnalysis() {
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function load(method, signal) {
    setError("");
    setBusy(true);
    try {
      const response = await fetch("/api/project/analysis", { method, signal });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "工程分析请求失败");
      if (!signal?.aborted) setData(result);
    } catch (cause) {
      if (!signal?.aborted) setError(cause.message);
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }

  useEffect(() => {
    const request = new AbortController();
    void load("GET", request.signal);
    return () => request.abort();
  }, []);

  const report = data?.report;
  const stale = report && (report.source_revision
    ? report.source_revision !== data.source_revision
    : report.source_job_count !== data.job_count);
  const generated = report?.generated_at ? new Date(report.generated_at * 1000).toLocaleString("zh-CN") : null;
  return <section class="job-overview">
    <header class="page-head"><h1>工程分析</h1>
      <button type="button" class="btn" onClick={() => route("/")}>返回任务中心</button>
    </header>
    {error && <p class="err" role="alert">{error}</p>}
    <section class="card task-panel">
      <div class="section-actions"><h2>跨任务 AI 结论</h2>
        <button type="button" class="btn primary" disabled={busy || data?.job_count === 0} onClick={() => load("POST")}>
          {busy ? "处理中…" : report ? "更新工程分析" : "生成工程分析"}
        </button>
      </div>
      {report ? <>
        <div class="project-report-meta">
          {generated && <span class="dim">生成于 {generated}</span>}
          {stale && <span class="tag warn" role="status">数据已变更，报告待更新</span>}
        </div>
        <p>{report.conclusion}</p>
        {report.priorities.length > 0 && <ul>{report.priorities.map((text, index) => <li key={index}>{text}</li>)}</ul>}
        <p class="dim">报告生成时有 {report.source_job_count} 个任务，抽取 {report.sampled_jobs.length} 个任务。当前共有 {data.job_count} 个任务。</p>
        <details><summary>查看参考任务</summary>
          <ul>{report.sampled_jobs.map((id) => <li key={id}><a href={`/jobs/${id}/overview`}>{id}</a></li>)}</ul>
        </details>
      </> : <p class="dim">{busy ? "正在读取或分析工程数据。" : "尚未生成跨任务的工程分析。"}</p>}
    </section>
    {data && <section class="card task-panel">
      <h2>平台统计 <span class="dim">{data.job_count} 个任务</span></h2>
      <p class="dim">按任务配置归组，用例状态根据各任务实际启用的执行阶段判定。</p>
      <div class="table-scroll">
        <table class="jobs-table" style={{ minWidth: 0 }}>
          <thead><tr><th>配置平台</th><th>任务数</th><th>通过用例</th><th>失败用例</th></tr></thead>
          <tbody>{data.platforms.map((row) => <tr key={row.target}>
            <td>{row.target}</td><td>{row.jobs}</td><td>{row.passed}</td><td>{row.failed}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </section>}
  </section>;
}
