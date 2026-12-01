import { useEffect } from "preact/hooks";
import { route, Route, matchRoute } from "./store/router.jsx";
import { Sidebar } from "./components/Sidebar.jsx";
import { JobList } from "./views/JobList.jsx";
import { NewJob } from "./views/NewJob.jsx";
import { JobDetail } from "./views/JobDetail.jsx";
import { JobOverview } from "./views/JobOverview.jsx";
import { CaseDetail } from "./views/CaseDetail.jsx";
import { Settings } from "./views/Settings.jsx";

function Redirect({ to }) {
  useEffect(() => route(to, true), []);
  return null;
}

export function App() {
  useEffect(() => {
    const onPop = () => route(location.pathname);
    window.addEventListener("popstate", onPop);
    route(location.pathname);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const jobMatch = matchRoute("/jobs/:id");
  const ovMatch = matchRoute("/jobs/:id/overview");
  const caseMatch = matchRoute("/jobs/:id/cases/:cid");

  return (
    <div class="layout">
      <Sidebar />
      <main class="main">
        <Route path="/">
          <JobList />
        </Route>
        <Route path="/jobs">
          <Redirect to="/" />
        </Route>
        <Route path="/new">
          <NewJob />
        </Route>
        {jobMatch && !ovMatch && !caseMatch && <JobDetail id={jobMatch.id} key={jobMatch.id} />}
        {ovMatch && <JobOverview id={ovMatch.id} key={ovMatch.id + "/ov"} />}
        {caseMatch && <CaseDetail id={caseMatch.id} cid={caseMatch.cid} key={caseMatch.cid} />}
        <Route path="/settings">
          <Settings />
        </Route>
      </main>
    </div>
  );
}
