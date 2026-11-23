# 只读产物查看开发交接

开发辅助 agent：`/root/development/viewers`。本记录为开发自测，不代替独立验收。

新增 `harness/artifact_views.py`，由 `web.py` 注册：

- `GET preview/<path>`：当前任务内 JSON/日志/DOT 等文本；1 MiB 截断、明确行号，返回 JSON，不作为 HTML 执行。
- `GET dot/<path>`：Graphviz `dot -Tsvg`，固定 argv、10 秒超时；拒绝图片/链接/本地文件属性；SVG 返回 CSP sandbox，禁止脚本及资源。
- `POST view-model {file}`：只允许任务内 ONNX，128 MiB 限额；返回 `netron/<token>/index.html`。内存会话最多128个，重启后重新打开。
- Netron 资源仅允许当前安装包的批准静态扩展名；模型固定 `model.onnx`，token绑定 campaign、文件和SHA256。拒绝查询参数、任务外文件、路径穿越、符号链接及更改后的模型。

Netron 固定 `9.3.7`，在 `requirements.txt` 固定依赖。MIT，Copyright (c) Lutz Roeder；完整许可保存在 `docs/licenses/NETRON-9.3.7-LICENSE.txt`，来源 [v9.3.7 LICENSE](https://raw.githubusercontent.com/lutzroeder/netron/v9.3.7/LICENSE)。不启动原 Netron HTTP server，不暴露 `/data/`。

离线补丁在响应时应用，原安装包不改：browser.js 禁用 age/consent/遥测启动、遥测对象替换为空实现、start只打开当前token模型（忽略query/hash/gist/远程URL）、_fetch限制同一token资源目录。补丁对上游结构做匹配检查，不匹配则拒绝启动。响应CSP限制connect-src self，禁frame/object；代理必须保留该CSP。保留Netron原版权与用户可见界面。未提供外部权重兄弟文件自动读取；此类模型不能完整解析时须下载原件处理，不扩大文件权限。

自测：

```text
wsl -d Ubuntu-20.04 -- /home/wyb/.local/share/mgv/venv/bin/python -m pytest /mnt/d/wyb/mgv/tests/test_artifact_views.py -q
4 passed
```

另将真实安装包的响应时补丁输出至 `/tmp/mgv-netron-browser.mjs`，Node24 `--check` 通过。

浏览器QA返修：首次完整解析被Netron内置缓存查询参数阻断。仅增加两种严格白名单：`<批准包内JSON资源>?version=9.3.7`（如onnx-metadata.json，不伪造不存在文件）、`model.onnx?cb=<纯数字>`；服务端与browser.js网络边界一致，其余查询（含url、重复字段、额外字段）继续拒绝。专项测试加入成功与拒绝场景。

覆盖路径/符号链接拒绝、文本注入作为数据、截断、危险DOT拒绝、真实Netron9.3.7资源补丁及CSP、token模型读取、query远程输入拒绝、未批准静态文件拒绝、模型SHA变化拒绝。测试中的model-bytes只验证文件传输边界，不冒充ONNX实际解析通过。真实浏览器离线解析和网络观察仍交独立验收；本开发未执行真实LLM/ATC。
