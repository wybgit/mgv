from pathlib import Path
import pytest
from harness.artifact_views import artifact, patch_browser
from harness.web import create_app


def test_artifact_scope_and_symlinks(tmp_path):
    folder = tmp_path / 'task'
    folder.mkdir()
    (folder / 'log.txt').write_text('safe')
    assert artifact(folder, 'log.txt').read_text() == 'safe'
    for name in ('../outside', '/etc/passwd', 'http://host/a', 'a\\b', './log.txt', 'missing'):
        with pytest.raises(ValueError):
            artifact(folder, name)
    try:
        (folder / 'alias.txt').symlink_to(folder / 'log.txt')
    except OSError:
        return
    with pytest.raises(ValueError):
        artifact(folder, 'alias.txt')


def test_preview_text_limits_and_dot_rejection(tmp_path):
    app = create_app(tmp_path)
    client = app.test_client()
    pid = client.post('/api/projects', json={'title': 'viewer'}).json['id']
    folder = tmp_path / 'projects' / pid
    (folder / 'log.txt').write_text('<script>alert(1)</script>\nsecond', encoding='utf-8')
    preview = client.get(f'/api/projects/{pid}/preview/log.txt')
    assert preview.json['lines'][0]['text'] == '<script>alert(1)</script>'
    assert preview.json['truncated'] is False
    (folder / 'unsafe.dot').write_text('digraph { a [image="/etc/passwd"] }')
    assert client.get(f'/api/projects/{pid}/dot/unsafe.dot').status_code == 400
    (folder / 'big.txt').write_bytes(b'a' * (1024 * 1024 + 5))
    assert client.get(f'/api/projects/{pid}/preview/big.txt').json['truncated']
    assert client.get(f'/api/projects/{pid}/preview/../settings.json').status_code == 400


def test_netron_patch_pinned_structure():
    source = '''class Host {
    constructor() { this._telemetry = new base.Telemetry(this._window); }
    async view() {
        await age();
        await consent();
        await telemetry();
    }
    async start() {
        const url = window.location.hash;
        this._openModel(url);
    }
    async _fetch(url, headers, encoding, callback, timeout) {
        return url;
    }
}'''
    result = patch_browser(source)
    assert 'window.location.hash' not in result
    assert 'await consent()' not in result
    assert "this._url('model.onnx')" in result
    assert 'target.origin !== folder.origin' in result
    assert 'new base.Telemetry' not in result
    with pytest.raises(ValueError):
        patch_browser('wrong version')


def test_netron_real_assets_when_installed(tmp_path):
    pytest.importorskip('netron')
    app = create_app(tmp_path)
    client = app.test_client()
    pid = client.post('/api/projects', json={'title': 'viewer'}).json['id']
    folder = tmp_path / 'projects' / pid
    (folder / 'model.onnx').write_bytes(b'model-bytes')
    result = client.post(f'/api/projects/{pid}/view-model', json={'file': 'model.onnx'})
    assert result.status_code == 200, result.json
    url = result.json['url']
    assert client.get(url).status_code == 200
    browser = client.get(url.replace('index.html', 'browser.js'))
    assert browser.status_code == 200
    assert b'await consent();' not in browser.data
    assert b"this._url('model.onnx')" in browser.data
    assert "connect-src 'self'" in browser.headers['Content-Security-Policy']
    assert client.get(url.replace('index.html', 'model.onnx')).data == b'model-bytes'
    assert client.get(url.replace('index.html', 'model.onnx') + '?cb=1795358075694').data == b'model-bytes'
    assert client.get(url.replace('index.html', 'onnx-metadata.json') + '?version=9.3.7').status_code == 200
    for query in ('cb=evil', 'cb=12&url=https://evil.test/a', 'cb=12&cb=13', 'version=9.3.7'):
        assert client.get(url.replace('index.html', 'model.onnx') + '?' + query).status_code == 400
    assert client.get(url.replace('index.html', 'onnx-metadata.json') + '?version=9.3.6').status_code == 400
    assert client.get(url + '?url=https://evil.test/a').status_code == 400
    assert client.get(url.replace('index.html', 'settings.json')).status_code == 400
    (folder / 'model.onnx').write_bytes(b'changed')
    assert client.get(url.replace('index.html', 'model.onnx')).status_code == 400
