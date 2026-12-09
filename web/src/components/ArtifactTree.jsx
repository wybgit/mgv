import { useEffect, useMemo, useState } from "preact/hooks";
import { ChevronDown, ChevronRight, Folder, FolderOpen, FileText } from "lucide-preact";

/** 产物树：stage 目录 → 可展开文件夹树（在线文件管理器形式），文件点击预览。 */

const KIND_LABEL = {
  release_om: "release OM", inst_om: "指令 OM", orig_om: "原始 OM", om_json: "OM 结构",
  atc_dot: "ATC 图", cmp_csv: "比对 CSV", sim_dump: "仿真 dump", perf_csv: "perf",
};

const KIND_ORDER = { release_om: 0, inst_om: 1, orig_om: 2, om_json: 3, atc_dot: 4,
                     cmp_csv: 5, perf_csv: 6, calib: 7, sim_dump: 8, mapper_log: 9, sim_log: 9 };

const FILE_ICONS = { onnx: "◉", om: "▣", json: "{}", npy: "≡", bin: "␀", txt: "≡", csv: "▦", dot: "◈", log: "▤" };

/** files: [{path,size,kind?}] → 嵌套树 {dirs: Map, files: []}。先剥掉所有文件共享的路径前缀，让树根即 stage 目录。 */
function buildTree(files) {
  const split = files.map((f) => f.path.split("/"));
  // 最长公共目录前缀（不含文件名）
  let common = 0;
  const first = split[0];
  outer: while (common < first.length - 1) {
    const seg = first[common];
    for (const parts of split) {
      if (parts[common] !== seg || parts.length - 1 <= common) break outer;
    }
    common++;
  }
  const root = { name: "", dirs: new Map(), files: [] };
  for (let i = 0; i < files.length; i++) {
    const parts = split[i];
    let node = root;
    for (let j = common; j < parts.length - 1; j++) {
      const seg = parts[j];
      if (!node.dirs.has(seg)) node.dirs.set(seg, { name: seg, dirs: new Map(), files: [] });
      node = node.dirs.get(seg);
    }
    node.files.push(files[i]);
  }
  return root;
}

/** 深度优先收集展开状态 key（目录全路径）。 */
function dirKeys(node, prefix, acc) {
  for (const [name, d] of node.dirs) {
    const key = prefix ? `${prefix}/${name}` : name;
    acc.push(key);
    dirKeys(d, key, acc);
  }
  return acc;
}

export function ArtifactTree({ jobId, caseId, stage, attempt, status, onView }) {
  const [files, setFiles] = useState(null);
  const [error, setError] = useState("");
  const [request, setRequest] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setError("");
    fetch("/api/jobs/" + jobId + "/cases/" + caseId + "/stages/" + stage + "?attempt=" + attempt,
      { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error("HTTP " + response.status);
        const data = await response.json();
        if (!Array.isArray(data.files)) throw new Error("响应格式不正确");
        if (!controller.signal.aborted) setFiles(data.files);
      })
      .catch((cause) => { if (!controller.signal.aborted) setError(cause.message); });
    return () => controller.abort();
  }, [jobId, caseId, stage, attempt, status, request]);

  // 默认展开到第 2 层目录（如 npu/、golden/），更深的 workspace 层折叠
  const [openDirs, setOpenDirs] = useState(() => new Set());
  useEffect(() => {
    if (!files?.length) return;
    const tree = buildTree(files);
    const depth2 = [];
    const walk = (node, prefix, depth) => {
      for (const [name, d] of node.dirs) {
        const key = prefix ? `${prefix}/${name}` : name;
        if (depth <= 1) depth2.push(key);
        walk(d, key, depth + 1);
      }
    };
    walk(tree, "", 0);
    setOpenDirs(new Set(depth2));
  }, [files]);

  const tree = useMemo(() => (files?.length ? buildTree(files) : null), [files]);
  const crumbs = useMemo(() => {
    if (!files?.length) return "";
    const split = files[0].path.split("/");
    let common = 0;
    outer: while (common < split.length - 1) {
      const seg = split[common];
      for (const f of files) {
        const parts = f.path.split("/");
        if (parts[common] !== seg || parts.length - 1 <= common) break outer;
      }
      common++;
    }
    return split.slice(0, common).join("/");
  }, [files]);

  const feedback = error && <div class="art-toolbar">
    <span class="err" role="alert">加载产物失败（{error}）</span>
    <button type="button" class="btn tiny" onClick={() => setRequest((n) => n + 1)}>重试产物加载</button>
  </div>;
  if (!tree) return <div class="artifacts">
    {feedback || <div class="dim" role="status">{files ? "暂无产物" : "正在加载产物…"}</div>}
  </div>;

  const toggle = (key) => setOpenDirs((prev) => {
    const next = new Set(prev);
    next.has(key) ? next.delete(key) : next.add(key);
    return next;
  });

  const nDirs = dirKeys(tree, "", []).length;
  return (
    <div class="artifacts">
      <div class="art-toolbar dim">
        <FolderOpen size={13} /> 产物树
        <span class="mono select-text art-path">…/{crumbs}</span>
        <span class="grow" />
        <span class="mono">{files.length} 文件 / {nDirs} 目录</span>
      </div>
      {feedback}
      <div class="art-tree">
        <TreeNode node={tree} prefix="" openDirs={openDirs} onToggle={toggle} jobId={jobId} onView={onView} />
      </div>
    </div>
  );
}

function TreeNode({ node, prefix, openDirs, onToggle, jobId, onView }) {
  const dirs = [...node.dirs.values()].sort((a, b) => a.name.localeCompare(b.name));
  // 关键产物（om/dot/csv）排前面，其余按名
  const files = [...node.files].sort((a, b) =>
    (KIND_ORDER[a.kind] ?? 5) - (KIND_ORDER[b.kind] ?? 5) || a.path.localeCompare(b.path));
  return (
    <div class="tree-children">
      {dirs.map((d) => {
        const key = prefix ? `${prefix}/${d.name}` : d.name;
        const open = openDirs.has(key);
        return (
          <div key={key} class="tree-item">
            <a class="tree-dir" href="#" aria-expanded={open} onClick={(e) => { e.preventDefault(); onToggle(key); }}>
              {open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
              {open ? <FolderOpen size={13} /> : <Folder size={13} />}
              <span class="mono">{d.name}</span>
            </a>
            {open && (
              <div class="tree-sub">
                <TreeNode node={d} prefix={key} openDirs={openDirs} onToggle={onToggle} jobId={jobId} onView={onView} />
              </div>
            )}
          </div>
        );
      })}
      {files.map((f) => (
        <FileRow key={f.path} f={f} jobId={jobId} onView={onView} />
      ))}
    </div>
  );
}

function FileRow({ f, jobId, onView }) {
  const name = f.path.split("/").pop();
  const ext = name.slice(name.lastIndexOf(".") + 1).toLowerCase();
  return (
    <a class="tree-file mono" href="#"
      title={`${f.path}（${(f.size / 1024).toFixed(1)}K）点击预览`}
      onClick={(e) => { e.preventDefault(); onView(f); }}>
      <span class="tree-caret" />
      <FileText size={13} />
      <span class="tree-fname">{name}</span>
      <span class="dim tree-size">{fmtSizeK(f.size)}</span>
      {f.kind && KIND_LABEL[f.kind] && <span class="chip static art-kind">{KIND_LABEL[f.kind]}</span>}
    </a>
  );
}

function fmtSizeK(n) {
  if (n == null) return "";
  if (n < 1024) return `${n}B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)}K`;
  return `${(n / 1024 / 1024).toFixed(1)}M`;
}
