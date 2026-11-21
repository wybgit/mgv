# 项目清晰度与质量流程：开发交接

- 状态：**待独立验收**。本文记录开发实现与自测，不签署验收通过。
- 开发 agent：`/root/development`。
- 设计来源：[design.md](design.md)，独立设计 agent `/root/design`，由协调者 `/root` 转发冻结任务单。
- 基线/交接版本：仓库尚无 Git 提交；原始初版文件已暂存，本轮修改位于共享工作区。未修改领域服务或核心验证语义。
- 开发范围：README、CONTRIBUTING、文档导航与运行指南、静态诊断界面、纯呈现 helper 自测。

## 改动与标准对应关系

| 标准 | 改动文件 | 实现说明 | 开发自测与交接 |
|---|---|---|---|
| UX-AC01 | README.md | 首屏说明测试工程师、构建目的、DSH 主入口、task 单模型单次验证、ATC-only；首次使用和开发接手两条路径 | 人工对照设计和链接检查；待独立验收 |
| UX-AC02 | docs/README.md、docs/RUNNING.md、README.md | 按用户指南、产品规格、开发扩展、质量记录分类；机器现场、API 配置和 CLI 移入运行指南，首页保留两条启动命令 | 4 份改动文档的本地 Markdown 链接全部存在；待独立验收 |
| UX-AC03 | static/index.html | 常驻提示声明 DSH 主入口、本页开发诊断定位及 ATC-only；任务模式提示重复限定当前范围 | 源码检查；未由开发 agent 做浏览器实测 |
| UX-AC04 | static/ui.mjs、app.js、style.css | 中文状态与原值 tooltip，执行完成使用中性状态；工具结果独立呈现，未配置/未执行/暂不支持不作红色失败；未知状态保留原值 | Node helper 自测覆盖状态、未知值和操作条件；待真实页面验收 |
| UX-AC05 | static/app.js | 分析默认展示判断、摘要、证据文件/行号/摘录与下一步建议；原始 JSON 默认折叠，缺字段有提示；疑似判断不称为确认 bug | 源码检查与 helper 判断映射自测；证据链接与浏览器行为待独立验收 |
| UX-AC06 | static/app.js、index.html | 无 planned 或正在执行时禁用执行按钮；请求锁覆盖提交和随后刷新；空需求、空规则、断连、错误 JSON 有明确反馈；details 以 task ID + 区块键恢复展开状态，焦点位于 task 内容时不替换该区域 | helper 自测操作条件；防双击、网络失败和轮询展开行为需由验收独立操作 |
| UX-AC07 | static/ui.mjs、app.js、style.css | 分离 statusView、assessmentView、stageLabel、artifactUrl、campaignState 和 renderAnalysis；源码展开为可维护命名函数，未知工具不分支硬编码 | Node helper 与 JS 语法检查通过；未改领域核心 |
| WF-AC01..03 | CONTRIBUTING.md | 链接协调者维护的独立 agent 流程与三个模板；明确开发自测不签验收、阻断退回、保留失败与复验记录 | 文档链接检查；门禁总规范由协调者维护，最终判断交独立验收 agent |

## 实际验证

开发自测环境：Windows 工作区 `D:\wyb\mgv`；Node 检查使用 WSL Ubuntu-20.04 的 nvm Node 24。

```text
node tests/test_ui_helpers.mjs
→ UI presentation helper checks passed
node --check harness/static/app.js
node --check harness/static/ui.mjs
→ 均退出 0
.venv/Scripts/python.exe -m pytest -q
→ 20 passed in 2.58s
git diff --check
→ 无空白错误；初次有 CRLF 提示，交接前归一化 LF
```

本地链接检查读取 README.md、CONTRIBUTING.md、docs/README.md、docs/RUNNING.md，解析 Markdown 相对链接并检查目标存在，结果为 passed。

本轮没有调用真实 LLM、ATC 或 Docker；没有更改验证接口和执行状态语义。纯 helper 检查不等于浏览器验收。协调者已准备 8601 临时合成数据实例，由协调者/独立验收角色完成实际页面行为检查，开发 agent 不把该操作冒称为自己的浏览器实测。

## 已知限制与验收关注点

- 仍是开发诊断页，完整 DSH 领域看板不在本轮范围。
- 高级工具配置仍为 JSON，默认折叠；不新增工具配置表单或后端 schema。
- 中文映射提供扩展点，未知值保留原文并以中性色兜底；未翻译原始日志或模型产生的历史英文摘要。
- 轮询保护 task 区域的展开与键盘焦点；批次和产物列表仍是只读刷新，不在本轮实现完整增量 DOM。
- 请求锁是前端操作保护，不提供后端跨客户端幂等保证。
- 开发没有签署 UX/WF 验收通过；以独立 acceptance.md 为准。

## 修复交接记录

暂无独立验收退回项。收到缺陷后在此追加编号、修复、实际自测与复验交接，保留首次结论。
