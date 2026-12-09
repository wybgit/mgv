import { useEffect, useState } from "preact/hooks";
import { disconnect, eventConnection, job, loadSnapshot, resetJob, subscribeEvents } from "../store/store.jsx";
import { route } from "../store/router.jsx";

export function useJobPage(id) {
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState("");
  const [historyError, setHistoryError] = useState(false);
  const [fetching, setFetching] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setFetching(true);
    setError("");
    setHistoryError(false);
    if (job.value.jobId !== id) resetJob(id);
    async function load() {
      try {
        const result = await loadSnapshot(id, signal);
        if (!result || signal.aborted) return;
        setHistoryError(result.historyError);
        subscribeEvents(id);
      } catch {
        if (!signal.aborted) setError("任务数据加载失败，请重试。");
      } finally {
        if (!signal.aborted) setFetching(false);
      }
    }
    void load();
    return () => { controller.abort(); disconnect(); };
  }, [id, revision]);

  const status = job.value.jobId === id ? job.value.status : "loading";
  return {
    error, historyError, fetching, reconnecting: eventConnection.value === "reconnecting",
    state: status === "notfound" && !fetching ? "missing"
      : ["loading", "notfound"].includes(status) ? error ? "error" : "loading"
      : "ready",
    retry: () => setRevision((value) => value + 1),
  };
}

export function JobPagePlaceholder({ view }) {
  if (view.state === "loading") return <div class="empty" role="status">正在加载任务…</div>;
  if (view.state === "error") return <div class="empty">
    <p role="alert">{view.error}</p>
    <button type="button" class="btn" onClick={view.retry}>重试</button>
  </div>;
  return <div class="empty">
    <p>任务不存在</p>
    <button type="button" class="btn" onClick={() => route("/")}>返回任务中心</button>
  </div>;
}

export function JobPageNotice({ view }) {
  let text = view.error || (view.historyError ? "历史日志加载失败，当前仍可查看任务状态。" : "");
  if (!text && view.reconnecting) text = "实时更新已断开，正在尝试重连。当前显示已加载的数据。";
  if (!text) return null;
  return <div class="card msg warn section-actions">
    <span role="status">{text}</span>
    <button type="button" class="btn tiny" onClick={view.retry} disabled={view.fetching}>重新加载</button>
  </div>;
}

export function JobExecutionFailure({ state, children }) {
  if (state.status !== "failed") return null;
  return <section class="card task-panel">
    <h2>{state.planStatus === "failed" ? "任务拆解失败" : "任务执行失败"}</h2>
    <p class="err" role="alert">{state.executionError || "任务未能完成，可查看任务日志定位原因。"}</p>
    {children}
  </section>;
}
