import { signal } from "@preact/signals";

const browserPath = () => location.pathname + location.search;
export const currentPath = signal(browserPath());

export function syncLocation() {
  currentPath.value = browserPath();
}

export function route(path, replace = false) {
  const next = new URL(path, location.href);
  if (next.href === location.href) return;
  if (replace) history.replaceState(null, "", next);
  else history.pushState(null, "", next);
  syncLocation();
}

export function parsePath(pattern, path) {
  const ps = pattern.split("/").filter(Boolean);
  const xs = path.split("/").filter(Boolean);
  if (ps.length !== xs.length) return null;
  const out = {};
  for (let i = 0; i < ps.length; i++) {
    if (ps[i].startsWith(":")) {
      try {
        const param = decodeURIComponent(xs[i]);
        if (/[\\/?#%]/.test(param)) return null;
        out[ps[i].slice(1)] = param;
      } catch {
        return null;
      }
    } else if (ps[i] !== xs[i]) return null;
  }
  return out;
}

export function matchRoute(pattern) {
  return parsePath(pattern, currentPath.value.split("?", 1)[0]);
}
