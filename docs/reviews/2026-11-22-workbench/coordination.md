# 工作台流程与验证交付件：协调记录

日期：2026-11-22。用户要求刷新规格及真实实现，不以模拟原型替代DSH产品页面。

角色：设计 /root/design；开发 /root/development；独立验收 /root/acceptance；协调 /root。沿用本项目AGENTS的顺序门禁。设计交接前不修改实现。

本轮用户确认的交付分类：测试设计（任务分析task拆解）、测试用例（每task一条）、测试资源（模型）、测试结果（逐工具转换结果及日志）、测试分析报告（用例疑似bug判断及任务覆盖完备性）。主流程为提交prompt→LLM拆解→各用例独立生成及验证→用例分析→任务分析及报告。同主题可继续补充，旧历史保留。

过程透明展示真实调用状态、API实际返回的推理摘要/流式输出、最终输出与错误；不承诺未公开的内部思维。完备性针对明确需求和已执行快照，不宣称有限用例证明无限模型组合完整。

G1 待设计；G2 未开始；G3 未开始。已有未提交改动为前轮产物，保留不覆盖。

## G1 与环境准备

设计agent交付WB-AC01..14并更新SPEC/ARCHITECTURE/PLAN/API/DSH_INTERACTION。协调者确认范围与最新用户授权一致，已交开发owner/root/development；开发辅助/root/development/backend负责调用记录、报告快照及交付索引。独立验收/root/acceptance已读设计，等待G2，不提前签署。

协调者实际核查：WSL /usr/bin/dot为Graphviz2.43.0，worker venv原无Netron，已从PyPI安装netron==9.3.7并实际import版本9.3.7。官方来源https://github.com/lutzroeder/netron，README确认Python本地运行方式与MIT许可。依赖固定、许可及资源路由归开发owner维护。本记录不表示查看器或DSH挂载已验收。

## 最新需求追踪

| 用户要求 | 规格/验收 |
|---|---|
| 流程引导、帮助移入悬浮/信息按钮 | R16；WB-AC02/03/12 |
| 泛化任务汇总全部task，每task一用例 | R02/03/16；WB-AC03/04 |
| prompt先LLM拆解、用例独立生成验证、末尾bug分析 | R02/10/13/17；WB-AC04/11 |
| 任务级覆盖完整性与报告 | R17/21；WB-AC06/07 |
| 五类输出件 | R18；WB-AC08 |
| 大模型调用过程与输出透明 | R19；WB-AC05 |
| JSON/ONNX Netron/DOT/日志在线查看定位 | R20；WB-AC09/10/14 |

执行后果、ATC-only范围和失败/未执行状态仍作为界面关键事实短文常驻，解释性文字使用可聚焦信息按钮，避免关键事实只在hover可见。当前没有凭据进入此记录。

## 真实浏览器与最终返修（续于2026-11-23）

协调者通过CUA在真实DSH3080完成导航slot→同源iframe→新建主题d6a41271870046dbab76d07107360d03。独立数据目录`/home/wyb/.local/share/mgv/workbench-qa-20261122`，未改已有用户任务。真实Intern规划Conv→Relu/opset13/FP32[1,3,8,8]；仅规划时0模型尝试、无模型、工具未执行；显式执行后ATC退出0并产出7381字节OM，用例LLM分析及自动任务报告v1完成。随后同主题追加[1,3,5,7]仅规划用例，手动v2/v3报告准确区分1完成/1未执行；v1显示未包含新增批次，旧报告不修改；v3新增report.md。

实际查看：JSON/日志按行预览；点击atc.log第28行存在原文并高亮。DOT隔离iframe内有真实SVG与Convolution等文本。Netron首次query兼容失败已退开发，修复后本地真实图呈现输入1×3×8×8、Conv权重4×3×3×3、Relu、输出1×4×6×6。根页资源库存只见3080，子frame脚本和样式均同会话相对/本机路径；这不是完整网络抓包，离线边界还由独立CSP/补丁和反例检查支持。

QA01报告跨用例证据与遗漏/重复覆盖、QA02键盘帮助、QA03上传控件窄屏溢出、QA04刷新计划选项、QA05伪ONNX错误均已退开发。前任独立验收实际复验33pytest、Node代理/草稿/语法与13源码身份一致，报告安全反例均拒绝，QA05旧引用不变；未签署G3前额度中断，保留其acceptance.md，不代签。新独立agent/root/final_acceptance接手并独立复跑相同检查及真实产物hash，结论见final-acceptance.md。

协调者新版复验：320px稳定后body.clientWidth=305、scrollWidth=305；Enter打开规则说明、Escape关闭；空需求/缺参考模型不提交；伪ONNX显示“ONNX无法解析或校验失败，原参考模型未改变”。QA06规则展开刷新丢失被退开发，稳定data-key返修后，分开工具操作展开→reload→重进，helpOpen=true、planOnly=true、limit=1和原草稿均恢复。DSH自身重载会回默认面板，需要重开插件入口，业务主题与草稿不丢。

断连测试仅停止本轮worker：页面显示连接失败；恢复worker后GET200且业务数据/草稿保留，但提示条仍失败，登记QA07退开发。只要求清除连接失败，不覆盖用户表单错误。等待最后候选和浏览器复验再收尾。

## 最终浏览器复验完成

最终app身份dfac3f781aa0e0a43a046fb2fd28cd17190cd990772e5c22db31702d6a4ff4f0。QA07新版实际停止本轮worker后显示“领域服务连接失败。草稿已保留，正在等待恢复。”；重启同data后自动轮询GET200并改为“连接已恢复。后台状态已重新同步。”。同主题原需求、上限1、仅计划true及shape规则帮助展开true均保留。页面最终保留真实DSH报告视图，默认viewport已恢复；未为UI返修重复执行ATC，原模型/工具结果保持。

最终独立门禁以/root/final_acceptance的final-acceptance.md为准，协调者不代签。运行worker继续使用隔离QA目录，正常脚本默认目录不变；DSH仍可通过本机3080入口访问。临时登录跳转仅用于不输出token的本机认证，检查后停止，不把登录token写入本文。

## G3 最终交付

2026-11-23，独立/root/final_acceptance签署G3通过，WB-AC01..14通过，QA01..07保留首次缺陷和复验。最终运行源码13项SHA与g2-files.json一致；app为dfac3f781aa0e0a43a046fb2fd28cd17190cd990772e5c22db31702d6a4ff4f0。本人没有代替独立验收签署。独立复跑33pytest、Node代理/草稿/连接实际函数及语法通过；真实ONNX/OM/日志证据/调用/版本manifest由验收再次直接核对。

本轮实现与文档在工作区，未据此声称新改动已推送GitHub。正常用户启动路径见docs/WORKBENCH.md和RUNNING.md。DSH3080及隔离QA worker保持运行供查看；本地可读报告副本data/workbench-report-v3.md与实际v3一致。没有重复执行ATC来验证纯前端状态修复。
