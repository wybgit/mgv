"""Task-scoped read-only previews. No generic file or URL proxy."""
import hashlib
import importlib.metadata
import importlib.util
import mimetypes
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
from uuid import uuid4

from flask import Response, jsonify, request, send_file

TEXT_LIMIT = 1024 * 1024
MODEL_LIMIT = 128 * 1024 * 1024
NETRON_VERSION = "9.3.7"
NETRON_CSP = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; font-src 'self'; worker-src 'self' blob:; object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'"


def artifact(root, name):
    """Reject aliases, traversal and symlinks before resolving a project file."""
    if not isinstance(name, str) or not name or '\\' in name or '\x00' in name:
        raise ValueError("无效产物路径")
    parts = PurePosixPath(name).parts
    if name.startswith('/') or any(p in ('..', '.') for p in name.split('/')) or ':' in name:
        raise ValueError("产物路径不能越过当前泛化任务")
    root = root.resolve()
    current = root
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("不允许预览符号链接")
    path = current.resolve()
    if root not in path.parents or not path.is_file():
        raise ValueError("产物不存在或不属于当前泛化任务")
    return path


def netron_root():
    if importlib.metadata.version('netron') != NETRON_VERSION:
        raise ValueError("离线查看器需要 netron==9.3.7；仍可下载模型")
    spec = importlib.util.find_spec('netron')
    if not spec or not spec.origin:
        raise ValueError("未安装本地 Netron；仍可下载模型")
    return Path(spec.origin).parent


def patch_browser(source):
    """Fail closed if the pinned upstream structure changed."""
    replacements = {
        'this._telemetry = new base.Telemetry(this._window);': "this._telemetry = {start: async () => {}, set: () => {}, send: () => {}, get: () => null};",
        '        await age();\n        await consent();\n        await telemetry();': '        // Offline MGV: no age/geolocation/consent/telemetry requests.',
    }
    for before, after in replacements.items():
        if source.count(before) != 1:
            raise ValueError("Netron 离线补丁版本不匹配；拒绝启动查看器")
        source = source.replace(before, after)
    start = source.index('    async start() {')
    # Find the next class method, not nested code. Upstream indents method
    # declarations four spaces and their body eight spaces.
    match = re.search(r'\n    (?:async )?[A-Za-z_$][\w$]*\([^\n]*\) \{', source[start + 1:])
    if not match:
        raise ValueError("Netron 启动补丁失败")
    end = start + 1 + match.start()
    source = source[:start] + "    async start() {\n        await this._openModel(this._url('model.onnx'), 'model.onnx', 'Task model');\n    }\n" + source[end:]
    signature = '    async _fetch(url, headers, encoding, callback, timeout) {'
    if source.count(signature) != 1:
        raise ValueError("Netron 网络边界补丁失败")
    source = source.replace(signature, signature + "\n        const target = new URL(url, window.location.href);\n        const folder = new URL('.', window.location.href);\n        const relative = target.pathname.slice(folder.pathname.length);\n        const queryAllowed = !target.search || (/^[A-Za-z0-9_-]+\\.json$/.test(relative) && target.search === '?version=9.3.7') || (relative === 'model.onnx' && /^\\?cb=[0-9]+$/.test(target.search));\n        if (target.origin !== folder.origin || !target.pathname.startsWith(folder.pathname) || !queryAllowed || target.hash) throw new Error('Offline viewer only permits this model and local assets.');")
    return source


def register(app, service, project):
    sessions = {}

    def root(pid):
        project(pid)
        return service.store.root / 'projects' / pid

    @app.get('/api/projects/<pid>/preview/<path:name>')
    def artifact_preview(pid, name):
        path = artifact(root(pid), name)
        if path.suffix.lower() not in ('.json', '.log', '.txt', '.dot', '.md', '.cfg', '.ini'):
            raise ValueError("该产物仅支持下载，不能作为文本预览")
        with path.open('rb') as stream:
            content = stream.read(TEXT_LIMIT + 1)
        truncated = len(content) > TEXT_LIMIT
        text = content[:TEXT_LIMIT].decode('utf-8', errors='replace')
        return jsonify(schema_version='1.0', file=name, type=path.suffix.lstrip('.'), text=text,
                       lines=[{'line': i + 1, 'text': line} for i, line in enumerate(text.splitlines())], truncated=truncated)

    @app.get('/api/projects/<pid>/dot/<path:name>')
    def artifact_dot(pid, name):
        path = artifact(root(pid), name)
        if path.suffix.lower() != '.dot' or path.stat().st_size > TEXT_LIMIT:
            raise ValueError("DOT 图只支持 1 MiB 内的 .dot 文件；可下载原文件")
        dot = shutil.which('dot')
        if not dot:
            raise ValueError("未安装 Graphviz，仍可查看 DOT 文本或下载")
        source = path.read_text(encoding='utf-8')
        # Graphviz must not fetch local images or load arbitrary linked files.
        if re.search(r'(?i)\b(image|shapefile|imagepath|fontpath|href|url)\s*=|<\s*img\b', source):
            raise ValueError("DOT 含外部资源或链接属性；仅提供安全文本查看")
        try:
            result = subprocess.run([dot, '-Tsvg'], input=source.encode(), stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, timeout=10, check=False)
        except (subprocess.TimeoutExpired, OSError):
            raise ValueError("DOT 图形渲染超时或环境不可用；仍可查看文本或下载")
        if result.returncode or len(result.stdout) > 8 * TEXT_LIMIT:
            raise ValueError("DOT 图形渲染失败或过大；仍可查看文本或下载")
        return Response(result.stdout, mimetype='image/svg+xml', headers={
            'Content-Security-Policy': "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src 'none'",
            'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-store'})

    @app.post('/api/projects/<pid>/view-model')
    def artifact_model(pid):
        name = request.get_json().get('file')
        path = artifact(root(pid), name)
        if path.suffix.lower() != '.onnx' or path.stat().st_size > MODEL_LIMIT:
            raise ValueError("离线模型查看仅支持 128 MiB 内 ONNX；仍可下载")
        try:
            assets = netron_root()
        except importlib.metadata.PackageNotFoundError:
            raise ValueError("未安装 netron==9.3.7；仍可下载模型")
        patch_browser((assets / 'browser.js').read_text(encoding='utf-8'))
        token = uuid4().hex
        sessions[token] = (pid, name, hashlib.sha256(path.read_bytes()).hexdigest())
        if len(sessions) > 128:
            sessions.pop(next(iter(sessions)))
        return jsonify(schema_version='1.0', url=f'/api/projects/{pid}/netron/{token}/index.html', offline=True, version=NETRON_VERSION)

    @app.get('/api/projects/<pid>/netron/<token>/<name>')
    def artifact_netron(pid, token, name):
        folder = root(pid)
        query = request.query_string.decode('ascii', errors='replace')
        query_allowed = not query or (re.fullmatch(r'[A-Za-z0-9_-]+\.json', name) and query == 'version=9.3.7') or (name == 'model.onnx' and re.fullmatch(r'cb=[0-9]+', query))
        if not query_allowed or token not in sessions or sessions[token][0] != pid:
            raise ValueError("无效离线模型会话")
        _, model_name, expected = sessions[token]
        headers = {'Content-Security-Policy': NETRON_CSP, 'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-store'}
        if name == 'model.onnx':
            path = artifact(folder, model_name)
            if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise ValueError("模型内容已变化，请重新打开查看器")
            response = send_file(path, mimetype='application/octet-stream')
            response.headers.update(headers)
            return response
        if not re.fullmatch(r'[A-Za-z0-9_-]+\.(js|json|css|png|ico|wasm)', name) and name != 'index.html':
            raise ValueError("未批准的离线查看资源")
        assets = netron_root()
        path = assets / name
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 16 * TEXT_LIMIT:
            raise ValueError("离线查看资源不存在或过大")
        if name == 'browser.js':
            return Response(patch_browser(path.read_text(encoding='utf-8')), mimetype='text/javascript', headers=headers)
        response = send_file(path, mimetype=mimetypes.guess_type(name)[0] or 'application/octet-stream')
        response.headers.update(headers)
        return response
