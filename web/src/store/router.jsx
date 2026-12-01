import { signal } from "@preact/signals";

export const currentPath = signal(location.pathname);
export const params = signal({});

export function route(path, replace = false) {
  if (replace) history.replaceState(null, "", path);
  else history.pushState(null, "", path);
  currentPath.value = path;
}

export function parsePath(pattern, path) {
  const ps = pattern.split("/").filter(Boolean);
  const xs = path.split("/").filter(Boolean);
  if (ps.length !== xs.length) return null;
  const out = {};
  for (let i = 0; i < ps.length; i++) {
    if (ps[i].startsWith(":")) out[ps[i].slice(1)] = decodeURIComponent(xs[i]);
    else if (ps[i] !== xs[i]) return null;
  }
  return out;
}

/** currentPath 变化时派生 params（渲染外写入 signal，避免渲染循环）。 */
export function matchRoute(pattern) {
  return parsePath(pattern, currentPath.value);
}

export function Route({ path, children }) {
  if (!matchRoute(path)) return null;
  return children;
}
