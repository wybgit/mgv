import { useEffect } from "preact/hooks";
import { refreshJobsList, jobsList } from "../store/store.jsx";
import { route } from "../store/router.jsx";

const STATUS_CLS = {
  running: "tag running", completed: "tag ok", failed: "tag fail",
  cancelled: "tag", paused: "tag warn", interrupted: "tag warn", loading: "tag",
};

export function JobList() {
  useEffect(() => {
    refreshJobsList();
    const t = setInterval(refreshJobsList, 5000);
    return () => clearInterval(t);
  }, []);

  const rows = jobsList.value;
  return (
    <section>
      <header class="page-head">
        <h1>任务中心</h1>
        <button class="btn primary" onClick={() => route("/new")}>新建验证任务</button>
      </header>
      {rows.length === 0 && <div class="empty">暂无任务 — 点击右上角创建</div>}
      <table class="jobs-table">
        <thead>
          <tr><th>ID</th><th>描述</th><th>状态</th><th>用例</th><th>结论</th><th>时间</th><th></th></tr>
        </thead>
        <tbody>
          {rows.map((j) => (
            <tr key={j.job_id} class="rowlink" onClick={() => route(`/jobs/${j.job_id}`)}>
              <td class="mono">{j.job_id}</td>
              <td class="prompt">{j.prompt}</td>
              <td><span class={STATUS_CLS[j.status] || "tag"}>{j.status}</span></td>
              <td class="mono">{j.passed_cases}/{j.total_cases}</td>
              <td>{j.verdict || "-"}</td>
              <td class="mono dim">{new Date(j.created_ts * 1000).toLocaleString()}</td>
              <td>›</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
