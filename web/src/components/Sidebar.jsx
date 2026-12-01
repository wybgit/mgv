import { route, currentPath } from "../store/router.jsx";
import { FlaskConical, Plus, Settings as Cog, HardDrive, Moon, Sun } from "lucide-preact";
import { useEffect, useState } from "preact/hooks";

function NavItem({ icon, label, path }) {
  const active = currentPath.value === path;
  return (
    <button class={"nav-item" + (active ? " active" : "")} onClick={() => route(path)}>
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
    <nav class="sidebar">
      <div class="brand" onClick={() => route("/")}>
        <HardDrive size={22} />
        <div>
          <b>mgv3</b>
          <small>ATC 泛化验证</small>
        </div>
      </div>
      <NavItem icon={<FlaskConical size={17} />} label="任务中心" path="/" />
      <NavItem icon={<Plus size={17} />} label="新建任务" path="/new" />
      <NavItem icon={<Cog size={17} />} label="设置" path="/settings" />
      <div class="grow"></div>
      <ThemeToggle />
    </nav>
  );
}
