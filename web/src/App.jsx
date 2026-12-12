import { useEffect, useLayoutEffect, useRef } from "preact/hooks";
import { currentPath, route, matchRoute, syncLocation } from "./store/router.jsx";
import { Sidebar } from "./components/Sidebar.jsx";
import { JobList } from "./views/JobList.jsx";
import { NewJob } from "./views/NewJob.jsx";
import { JobDetail } from "./views/JobDetail.jsx";
import { JobOverview } from "./views/JobOverview.jsx";
import { CaseDetail } from "./views/CaseDetail.jsx";
import { Settings } from "./views/Settings.jsx";
import { ProjectAnalysis } from "./views/ProjectAnalysis.jsx";
import { JobWorkbench } from "./views/JobWorkbench.jsx";
import { ScenarioPicker } from "./components/ScenarioPicker.jsx";

function Redirect({ to }) {
  useEffect(() => route(to, true), []);
  return null;
}

function MissingPage() {
  return (
    <section class="empty">
      <h1>页面不存在</h1>
      <p><a href="/" onClick={(event) => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        route("/");
      }}>返回任务中心</a></p>
    </section>
  );
}

export function App() {
  const mainRef = useRef(null);
  const path = currentPath.value;
  const pathname = path.split("?", 1)[0];
  const previous = useRef(pathname);

  useLayoutEffect(() => {
    if (previous.current === pathname) return;
    previous.current = pathname;
    mainRef.current?.scrollTo(0, 0);
    mainRef.current?.focus({ preventScroll: true });
  }, [pathname]);

  useEffect(() => {
    window.addEventListener("popstate", syncLocation);
    syncLocation();
    return () => window.removeEventListener("popstate", syncLocation);
  }, []);

  const jobMatch = matchRoute("/jobs/:id");
  const ovMatch = matchRoute("/jobs/:id/overview");
  const runMatch = matchRoute("/jobs/:id/run");
  const artifactsMatch = matchRoute("/jobs/:id/artifacts");
  const caseMatch = matchRoute("/jobs/:id/cases/:cid");
  let page;
  if (matchRoute("/")) page = <JobList />;
  else if (matchRoute("/jobs")) page = <Redirect to="/" />;
  else if (matchRoute("/new")) page = <NewJob />;
  else if (matchRoute("/settings")) page = <Settings />;
  else if (matchRoute("/knowledge")) page = <section><header class="page-head"><h1>测试知识库</h1></header>
    <ScenarioPicker standalone />
  </section>;
  else if (matchRoute("/project/analysis")) page = <ProjectAnalysis />;
  else if (jobMatch) page = <JobDetail id={jobMatch.id} key={jobMatch.id} />;
  else if (ovMatch) page = <JobOverview id={ovMatch.id} key={ovMatch.id + "/ov"} />;
  else if (runMatch) page = <JobWorkbench id={runMatch.id} key={runMatch.id} />;
  else if (artifactsMatch) page = <JobWorkbench id={artifactsMatch.id} artifacts key={artifactsMatch.id} />;
  else if (caseMatch) page = <CaseDetail id={caseMatch.id} cid={caseMatch.cid}
    search={path.slice(pathname.length)} key={path} />;
  else page = <MissingPage />;

  return (
    <div class="layout">
      <Sidebar />
      <main class="main" ref={mainRef} tabIndex={-1}>
        {page}
      </main>
    </div>
  );
}
