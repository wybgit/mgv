# 项目清晰度与质量基础：独立验收

- 验收 agent：`/root/acceptance`，与设计 `/root/design`、开发 `/root/development` 为不同 agent。
- 设计来源：[design.md](design.md)。开发交接：[development.md](development.md)。协调与浏览器行为证据：[coordination.md](coordination.md)。
- 日期：2026-11-21。验收对象为未提交的共享工作区，不存在基线提交号。
- 范围：本轮项目说明、文档导航、诊断界面呈现与交互、独立 agent 流程。未重新认证全部 DSL、DSH 或 ATC 产品能力。
- 验收 agent 只读取实现、运行独立检查并编写本报告，没有修改被验收实现，也没有调用浏览器自动化。

## 最终结论

**本轮 G3 通过。** UX-AC01..07、WF-AC01..03 均有实际证据；无未关闭阻断项。

首次检查发现浏览器证据对应的文件哈希与最终交接版本不同，曾阻断沿用该证据签署通过。协调者重新加载最终版本并执行关键行为复验，最终哈希经本 agent 独立核对一致，证据问题已关闭；首次发现和复验均予保留。

该结论只适用于设计冻结的质量基础范围。完整 DSH 领域看板、宿主模型桥接、客户知识库、仿真/精度、自定义算子与无限模式仍未验收，不因本报告转为已完成。

## 逐项结论

| 标准 | 结论 | 实际证据 | 阻断状态 |
|---|---|---|---|
| UX-AC01 | 通过 | 独立阅读 README 首屏可识别工程师用户、泛化目的、DSH 主入口、task 单模型单次验证及 ATC-only；首次使用/开发接手两条路径分别列明 | 无 |
| UX-AC02 | 通过 | docs/README 按用户、规格、开发扩展、质量记录分类；机器环境移入 RUNNING；53 个入口文档相对链接检查通过，目标/状态/证据区别明确 | 无 |
| UX-AC03 | 通过 | 独立核对 index.html 常驻说明和 HTTP 响应；协调者对最终版本浏览器复验可见开发诊断、DSH 及 ATC-only 范围 | 无 |
| UX-AC04 | 通过 | 独立运行 status helper 检查并读实际渲染代码；completed 为中性、转换结果单列，未配置/暂不支持不标红，not_run 为未执行，未知值保留原文；最终版本浏览器证据一致 | 无 |
| UX-AC05 | 通过 | renderAnalysis 默认呈现判断、摘要、文件/行号/摘录与建议；JSON 使用折叠 details；字段缺失有兜底和疑似判断说明。协调者浏览器核对缺字段/证据样例，本 agent 独立确认 HTTP 文件与路径构建接口可用 | 无 |
| UX-AC06 | 通过 | 无计划禁用执行有 helper 和独立实际 handler 检查；延迟 POST Promise 期间生成/执行各重复调用两次均仅发送一次；网络 reject 有中文反馈且解锁。轮询保留 details 与重连反馈来自协调者实际浏览器记录，并经最终版本复验 | 无 |
| UX-AC07 | 通过 | 独立检查 statusView、assessmentView、stageLabel、artifactUrl、campaignState 与 renderAnalysis 等命名边界；未知工具走通用结果展示，无工具名硬编码；JS 语法及 helper 检查通过 | 无 |
| WF-AC01 | 通过 | 三个真实独立任务身份与设计→开发→验收交接可查；开发记录标明待独立验收，本报告由独立验收 agent 编写 | 无 |
| WF-AC02 | 通过 | design/development/coordination/acceptance 均为本轮实际记录，不只是空模板；明确无提交基线，未将历史初版开发测试倒签为本轮独立验收 | 无 |
| WF-AC03 | 通过 | 工作流明确阻断退开发、设计变化回设计、复验保留首次失败；本轮证据版本问题实际退回协调复验并关闭。逐条标准在本报告有结论与证据，没有用开发自测代签 | 无 |

## 独立检查记录

环境为 Windows 工作区 `D:\wyb\mgv`；Python 使用仓库 `.venv`；Node 使用 WSL Ubuntu-20.04 的 `/home/wyb/.nvm/versions/node/v24.22.3/bin/node`。

| 检查 | 实际执行方式 | 结果 |
|---|---|---|
| 核心回归 | `.venv\Scripts\python.exe -m pytest -q` | 20 passed in 2.26s，退出 0 |
| 呈现 helper | `wsl -d Ubuntu-20.04 -- /home/wyb/.nvm/versions/node/v24.22.3/bin/node tests/test_ui_helpers.mjs` | 状态、未知兜底、路径、转义与操作条件检查通过 |
| JS 语法 | 同一 Node 执行 `--check harness/static/app.js` 和 `--check harness/static/ui.mjs` | 均退出 0 |
| 空白检查 | `git diff --check`、`git diff --cached --check` | 均无空白错误 |
| 文档链接 | 独立 Python 脚本解析 README、CONTRIBUTING、AGENTS、文档导航、RUNNING、工作流及三个模板的 Markdown 相对链接 | 53 个目标均存在；外部链接、锚点和模板占位符不混入本地文件判断 |
| 服务资源 | 独立 Python urllib 请求 8601 的 `/`、`/static/app.js`、`/static/ui.mjs`、`/static/style.css`、合成 campaign 详情和 files | 六项均 HTTP 200；JS module 的 MIME 为 text/javascript |
| 防重复提交 | 独立 Node VM 载入当前 app.js 的实际函数和事件处理器，注入最小 DOM、实际 ui.mjs helper 和延迟 fetch Promise；执行如下行为断言 | 全部通过，非浏览器双击实测，非后端幂等保证 |

防重复提交检查的实际调用方式为 PowerShell here-string 经 stdin 传入：

```text
wsl -d Ubuntu-20.04 -- /home/wyb/.nvm/versions/node/v24.22.3/bin/node --input-type=module
```

该脚本从磁盘读取 app.js，移除 import 与自动初始化调用后，在 VM 中直接执行原函数；import 的 helper 仍来自实际 ui.mjs，不复制 submitOnce 的实现。独立断言包括：

1. 空计划时 executeButton.disabled 为 true。
2. 第一次生成 POST 未 resolve 时再次调用同一 onclick，POST 计数仍为 1，按钮禁用。
3. resolve 后 handler 正常结束，请求锁解除。
4. 存在 planned task 时执行按钮启用；执行 POST 挂起期间再次调用 onclick，POST 计数仍为 1。
5. fetch reject 后显示“无法连接本地服务”，请求锁解除。

本检查隔离网络延迟而不访问真实 LLM/ATC；与协调者的真实 DOM/轮询检查互补，不能将其写成完整浏览器自动化。

## 浏览器证据的来源和适用范围

浏览器操作由协调者 `/root` 使用 CUA 实际完成，详见 coordination.md；本 agent 没有冒称亲自进行了这些操作。证据使用隔离的 8601 服务和 `data/quality-review` 合成数据，不代表本轮重新执行真实 ATC。

本 agent 已独立读取协调者最终复验记录、检查对应实现和服务资源，并核对以下最终 SHA256：

| 文件 | SHA256 |
|---|---|
| app.js | D1BC2315CE28F652947C785B6ABE4B2812C0045191C1F977D2E5F64B9664C086 |
| ui.mjs | 41C8404A527F8F1E3AC9D71C5D6B5717233F84699ED998897F8C3C4A3572C2E7 |
| index.html | BD722AA6034620AFFAD0B3849E46E095CCE72864CE595B9273D857124E5A30DF |
| style.css | 3CFD4AE8D3E36EFBAA450CCD55B6F5398A971645A7A3D3635CA955FBD58AF3C8 |

## 缺陷与复验

| 编号 | 首次发现 | 处理与复验 | 最终状态 |
|---|---|---|---|
| QA-01 | 协调者首次浏览器检查的 app.js/index.html/style.css 哈希与最终工作区不同，不能直接作为最终版本行为证据；仅按 LF/CRLF 或尾部换行变体计算未能匹配旧哈希 | 退回协调者提供最终版本证据；协调者重新加载页面并检查定位、状态区别、分析和未知兜底，展开 JSON 后将焦点移至 task 外再刷新，保持 open=true。独立核对四文件最终哈希均一致；原证据与本记录保留 | 已关闭；无实现功能缺陷 |

后续建议，不阻断本轮：将独立的延迟 Promise handler 检查纳入常规自动化回归；后续再整理原 SPEC 中密集需求段落的排版。两项均未擅自扩大本轮设计范围。

## 门禁说明

G1 设计和 G2 开发交接均有独立角色产物；本报告关闭本轮 G3。协调者可据此更新协调记录中的交付状态，但不得将此结论扩展到未验收的产品能力。
