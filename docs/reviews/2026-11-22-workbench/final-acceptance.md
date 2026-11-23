# 真实 DSH 工作台：最终独立复验

复验日期：2026-11-23（Asia/Shanghai）。验收 agent：`/root/final_acceptance`；设计 `/root/design`，开发 `/root/development` 及其辅助，浏览器代操作 `/root`。

前任验收 `/root/acceptance` 因额度限制停止，保留其 [原始验收记录](acceptance.md)。本文接手复验，未修改实现，不把前任或协调者操作冒称本人执行。基线提交 `a0f71c1d353863d3c489332ba60774dc240e8ee4`；本轮仍为未提交工作区，以 [最终源码清单](g2-files.json) 锁定版本。

**最终结论：G3 通过。** WB-AC01..14 在本工作项边界内通过，WB-QA01..07 均已修复并复验，无未关闭阻断项。通过依据为本人独立源码/测试/真实产物核验、前任可追踪独立检查，以及明确归属于协调者的实际浏览器代操作，不是开发自测自签。

## 本人独立执行

- 分别核对 QA06 与 QA07 两次 `g2-files.json` 中 13 份运行源码：SHA256 和字节数全部一致。QA07 最终 `harness/workbench/app.js` SHA256 为 `dfac3f781aa0e0a43a046fb2fd28cd17190cd990772e5c22db31702d6a4ff4f0`；此前 QA06 的 `e42e5f34e5596a6df6f22c4af840b2d35dc61d4920d251e881c3e493764ce05e` 为被替换候选，不用于签署最终版。
- WSL worker venv 执行全量 `python -m pytest -q`：**33 passed in 3.62s**。
- WSL Node24 执行 `node --test tests/test_dsh_proxy.mjs`：1 项通过；`node tests/test_workbench_draft.mjs` 通过；`node --check harness/workbench/app.js` 退出0。
- QA07 仅更改客户端连接消息来源管理后，本人重新执行 `node tests/test_workbench_connection.mjs`、草稿函数测试和脚本语法检查均通过：断连显示错误、成功恢复只清连接错误，普通表单/上传错误不会被成功轮询吞掉。
- 本人使用Python urllib对真实DSH3080的工作台、projects API及附加任意URL query请求发送恶意Origin：3项均403，没有读取或使用登录token。
- 独立读取本轮真实任务目录，重新执行 ONNX `full_check=True`，核对 7,381 字节 OM，SHA256 为 `f6b94b3bd6ce09957bd9edf9c3f9dd10cb4391014674d472e406a35facf5aaac`；5 条用例分析证据按文件、行号和原文摘录全部匹配。
- 独立核对 8 条本轮 Intern-S2 调用记录，角色包括 Planner、Generator、Reviewer、Analyst、CoverageAnalyst，终态和开始/结束时间完整，均为非流式且 reasoning_available=false；没有重新调用 LLM 或 ATC。
- 独立重新计算 v1/v2/v3 的 manifest 规范 SHA256，与各报告一致；各快照的31/36/36项证据文件当前哈希全部一致。v1仍为1批1用例；v2/v3为2批2用例，后加用例仍planned、0次模型尝试。v3有可读 `report.md`。
- v1/v2 `report.json` SHA256仍为 `1863710c4452d86a8b5662c5fa540d533fc21b5e8199857ef56217b1289237fd`、`dd7efcb29098ccde532c625d8bb0e2f17ca520a7a08ed309a41d8a43c73aaed9`，与前任追加前检查值相同。旧报告未补写Markdown，历史未覆盖。

命令在仓库 `/mnt/d/wyb/mgv` 执行，解释器为 `/home/wyb/.local/share/mgv/venv/bin/python` 和 nvm Node24。真实数据根目录为 `/home/wyb/.local/share/mgv/workbench-qa-20261122/projects/d6a41271870046dbab76d07107360d03`。OM和真实模型来自协调者本轮通过DSH页面提交的任务，不是历史smoke示例。

## 首次问题与复验

| 问题 | 首次证据来源 | 最终独立检查/状态 |
|---|---|---|
| WB-QA01 覆盖证据跨用例、遗漏或重复行被接受 | 前任验收故障注入 | 本人复跑3项反例均降级确定性事实，源码要求完整唯一ID集合、逐用例证据绑定；通过 |
| WB-QA02 规则说明不可键盘访问 | 前任源码检查 | 已改原生details/summary和Escape；协调者最终浏览器Enter展开、Escape关闭通过 |
| WB-QA03 320px上传区域溢出 | 协调者浏览器305/339 | 源码限制fieldset和file最小宽；协调者最终稳定布局305/305，通过，已恢复默认视口 |
| WB-QA04 刷新将仅规划重置为自动执行 | 协调者浏览器 | 本人实际草稿函数测试确认上限1、仅规划true、规则/用途及主题隔离恢复；协调者报告实际刷新恢复；通过 |
| WB-QA05 无效ONNX返回500 | 协调者上传测试 | 本人复跑API反例确认400、原引用不变、新无效文件清理；协调者报告实际页面显示可读错误；通过 |
| WB-QA06 规则说明展开状态刷新丢失 | 协调者最终浏览器 | 已加稳定键及初始化恢复，本人实际restoreDraft函数测试通过；协调者分次操作Enter展开→reload→重进宿主，仍open=true；通过 |
| WB-QA07 服务已恢复但连接错误条不消失 | 协调者断连/重启测试 | 本人连接来源函数测试通过；协调者对dfac候选实际停/启自己worker，错误条自动变为连接已恢复且原草稿/选项/展开保持；通过 |

## 逐条标准

| 标准 | 结论 | 证据与边界 |
|---|---|---|
| WB-AC01 | 通过 | 正式bundle、main/sidebar slot、宿主admission和固定同源代理源码；代理测试通过；协调者真实DSH导航/页面连接观察 |
| WB-AC02 | 通过 | 流程条、下一步、原生帮助；协调者最终键盘Enter展开、Escape关闭、QA06刷新保留通过 |
| WB-AC03 | 通过 | 真实仅规划→显式执行、追加批次的产物与调用记录；独立服务测试；上传原件两种用途和缺模型前端阻止 |
| WB-AC04 | 通过 | 本人核实本轮真实生成/ONNX/ATC/用例分析/任务报告；用例失败隔离及合法模型不回炉测试通过 |
| WB-AC05 | 通过 | 本人核对实际调用记录、错误脱敏测试；明确非流式等待，未提供reasoning时不可用，不伪造思考 |
| WB-AC06 | 通过 | 本人重算3个版本的manifest及证据哈希，旧报告未覆盖，后加planned用例为未执行；报告忙锁测试 |
| WB-AC07 | 通过 | 范围限定、程序facts保留、逐task证据与完整唯一集合校验，跨task/缺行/重复反例通过；不证明无限空间完备 |
| WB-AC08 | 通过 | 五类投影及实际test-design/case/model/tool/analysis/report产物；仅规划无ONNX测试；v3 Markdown |
| WB-AC09 | 通过 | 固定Netron9.3.7本地资源测试、版本/query/模型哈希边界；协调者本轮实际Conv/Relu图解析观察 |
| WB-AC10 | 通过 | 文本textContent、行号/搜索及隔离DOT实现；查看器测试；协调者日志28行定位及真实DOT SVG观察 |
| WB-AC11 | 通过 | 程序结果与LLM分层、中性状态测试；本轮ATC通过而仿真/精度not_run；分析降级不改工具结果 |
| WB-AC12 | 通过 | 草稿/选项/主题隔离、busy/上传/未知状态有独立测试；协调者最终浏览器320宽305/305、空需求/缺模型阻止、伪ONNX可读错误、刷新草稿/展开/选项恢复；dfac候选实际断连/恢复显示及状态保留通过 |
| WB-AC13 | 通过 | 本人独立核验真实产物及最终运行源码；浏览器操作明确由协调者完成；本轮实际DSH/LLM/ATC/报告/查看器证据齐备，没有以mock替代真实链路 |
| WB-AC14 | 通过（有范围） | 本人查看器/代理测试及源码检查；前任任务路径/symlink/任意URL/跨tasktoken/恶意Origin检查；本地资源CSP与离线补丁。无完整全子frame网络抓包，不宣称已做完整流量审计 |

网络观察的边界：协调者报告根页资源库存21项均为127.0.0.1:3080，子frame的实际script/link为本会话相对或3080地址，浏览器error/warn空。结合本人源码/响应测试确认Netron禁用遥测/定位/远程模型入口、fetch白名单与connect-src self CSP；这不等于完整网络trace。

最终浏览器代操作记录（协调者提供，本人未亲自点击）：dfac候选停掉本轮自有worker后，页面显示“领域服务连接失败。草稿已保留，正在等待恢复。”；同数据目录重启worker、轮询GET200后自动显示“连接已恢复。后台状态已重新同步。”。同主题原需求全文、上限1、仅规划true及静态形状规则说明展开true均保持。最终页面为测试分析报告，DSH正式导航可见，视口已恢复默认。QA06是分次工具操作Enter展开→reload→重进宿主。

## 交付边界

本轮只验收可信单用户开发部署的真实DSH工作台与SS928 ATC-only流程。宿主模型provider桥接、团队权限、覆盖矩阵、暂停恢复、无限模式、自定义算子、仿真和精度不属于已完成能力。实际LLM链路是非流式；可见状态、返回输出和API提供的摘要，不提供模型隐藏思维链。
