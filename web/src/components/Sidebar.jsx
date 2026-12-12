import { currentPath, matchRoute, route } from "../store/router.jsx";
import { ChartColumn, BookOpen, FlaskConical, Plus, Settings as Cog, Layers3, Moon, Sun } from "lucide-preact";
import { useEffect, useState } from "preact/hooks";

function NavItem({ icon, label, path }) {
  const current = !!matchRoute(path);
  const active = current || (path === "/" && currentPath.value.startsWith("/jobs/"));
  return (
    <button type="button" class={"nav-item" + (active ? " active" : "")}
      title={label} aria-current={current ? "page" : active ? "location" : undefined} onClick={() => { if (!current) route(path); }}>
      {icon}
      <span>{label}</span>
    </button>
  );
}

function ThemeToggle() {
  const [theme, setTheme] = useState(document.documentElement.dataset.theme || "light");
  const toggle = () => {
    const next = theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    localStorage.setItem("mgv-theme", next);
    setTheme(next);
  };
  useEffect(() => {
    const saved = localStorage.getItem("mgv-theme");
    if (saved && saved !== document.documentElement.dataset.theme) {
      document.documentElement.dataset.theme = saved;
      setTheme(saved);
    }
  }, []);
  return (
    <button class="icon-btn" title={theme === "dark" ? "切换为浅色主题" : "切换为深色主题"} onClick={toggle}>
      {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
    </button>
  );
}

export function Sidebar() {
  return (
    <nav class="sidebar" aria-label="主导航">
      <a class="brand" href="/" aria-label="mgv 首页" onClick={(event) => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        route("/");
      }}>
        <span class="brand-mark"><Layers3 size={20} aria-hidden="true" /></span>
        <div>
          <b>mgv</b>
          <small>ATC 泛化验证</small>
        </div>
      </a>
      <NavItem icon={<FlaskConical size={17} />} label="任务中心" path="/" />
      <NavItem icon={<Plus size={17} />} label="新建任务" path="/new" />
      <NavItem icon={<BookOpen size={17} />} label="测试知识库" path="/knowledge" />
      <NavItem icon={<ChartColumn size={17} />} label="工程分析" path="/project/analysis" />
      <div class="grow"></div>
      <NavItem icon={<Cog size={17} />} label="设置" path="/settings" />
      <ThemeToggle />
    </nav>
  );
}
