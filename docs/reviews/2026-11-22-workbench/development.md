# 真实 DSH 工作台开发交接

开发 owner：`/root/development`；开发辅助：`/root/development/backend`、`/root/development/viewers`。设计为 `/root/design`，验收由独立 `/root/acceptance` 负责。本记录不是验收通过声明。

本轮新增真实工作台，未修改前轮模拟原型。保留仓库原有未提交文件，未覆盖此前 SS928 产物。实现位于 `integrations/dsh/client.js`、`proxy.js`、`harness/workbench/`、`workbench.py`、`workbench_api.py`、`artifact_views.py`，以及 service/web 最小接入。使用/接口文档为 `docs/WORKBENCH.md`、`docs/API.md`；辅助记录为 [后端交接](backend-development.md)、[查看器交接](viewer-development.md)。

## 逐项交接

| 标准 | 实现与当前证据 |
| --- | --- |
| WB-AC01 | 正式 package `./client` + dsh.client 声明；DSH lazy module注册 main/sidebar.panellist，iframe载入同源页面。代理调用 connection.requestRejection，固定loopback/方法路径白名单，保留worker Origin防护与CSP。协调者已在真实DSH点击导航看到页面，待独立验收。 |
| WB-AC02 | 常驻流程条、真实阶段与下一步提示、首次需求文案；details帮助可键盘触发、Escape关闭。 |
| WB-AC03 | API创建/规划/执行全部待执行/追加/上传；参考结构与原样验证独立，原样缺模型前端阻止。批次按关联task推导执行状态而非改历史计划。 |
| WB-AC04 | 真实计划→模型/输入/独立工具→末尾分析→自动报告；领域pipeline既有失败隔离保留。仅规划不生成ONNX的测试通过。 |
| WB-AC05 | 调用开始/结束/错误均落calls，真实API输出脱敏；非流式等待明示；reasoning_available按实际API。UI显示可读摘要及折叠元数据。 |
| WB-AC06 | 终态自动/手动版本报告，深拷贝manifest+SHA，report_busy阻止追加污染；旧报告新增差异提示。新增不可变可读report.md，旧报告不补写覆写。 |
| WB-AC07 | 范围限定常驻；task证据事实与需求批次关联，缺用例/中性工具/无证据明确unknown或gap；不证明无限空间完备。 |
| WB-AC08 | 五类真实文件投影；每新batch test-design.json，每task cases/id.json；资源/结果/分析按实际文件提供，缺少时显示未生成。 |
| WB-AC09 | 固定Netron9.3.7本地token封装；禁遥测、consent、外部URL，CSP阻外联，模型固定hash。初轮浏览器发现Netron官方cache query被拒，已退viewer修复，须复验实际模型解析。 |
| WB-AC10 | 文本按行、搜索、证据定位；DOT固定argv/限时Graphviz、外部属性拒绝及SVG CSP sandbox。日志定位改为内部pre滚动，防止modal标题被滚出。 |
| WB-AC11 | 执行状态、逐工具结果、LLM判断分层，转换通过中文显示；not_configured等中性；精度not_run。 |
| WB-AC12 | 请求锁/忙锁、空需求/规则、服务断连、上传失败/未知状态兜底；草稿/选择/tab与展开保留；原生键盘控件。 |
| WB-AC13 | 独立验收尚未签署；真实宿主、LLM、ATC/OM和浏览器操作由协调者记录，不能将本开发自测替代验收。 |
| WB-AC14 | 任务范围、symlink/穿越/任意URL拒绝；文本转义，DOT隔离；代理保留CSP、认证、取消和60秒请求超时。Netron许可、离线补丁有单独记录，网络观察交独立验收。 |

## 自测

```text
wsl -d Ubuntu-20.04 -- bash -lc 'cd /mnt/d/wyb/mgv; /home/wyb/.local/share/mgv/venv/bin/python -m pytest -q'
29 passed（冻结候选复跑通过；WSL真实Graphviz与固定Netron包参与查看器检查）

wsl -d Ubuntu-20.04 -- bash -lc 'source /home/wyb/.nvm/nvm.sh; node /mnt/d/wyb/mgv/tests/test_dsh_proxy.mjs; node --check /mnt/d/wyb/mgv/harness/workbench/app.js'
DSH proxy route/admission checks passed；语法检查通过。
```

测试覆盖报告旧版本/配置/哈希保留、分析降级、真实调用异常脱敏、仅规划无模型、Origin/忙锁、代理方法/路径/认证、查看器边界和固定包补丁；mock ATC仅用于失败隔离单测，不作为真实转换证据。默认测试未调用真实LLM/ATC。

## 协调者实际操作与缺陷修复

运行数据隔离于 `/home/wyb/.local/share/mgv/workbench-qa-20261122`。DSH3080、worker8600，登录token仅在本机日志，本文不记录。协调者报告真实主题 `d6a41271870046dbab76d07107360d03` 完成Conv→Relu生成、ATC conversion_passed、7381字节OM、真实末尾LLM日志分析与报告v1；新增第二批计划用例后手动部分报告v2。以上为协调者代操作信息，最终身份/哈希/版本以其coordination与验收证据为准。

开发修复：首次流程引导/首批名称、规划忙锁、执行后批次状态、工具中文标签、modal内部定位、旧报告新增范围提示、Markdown交付。Netron query兼容缺陷已按批准静态JSON固定version和模型纯数字cb白名单修复，需实际浏览器复验。所有修复在G2冻结前完成，不能沿用前版浏览器证据签署最终版。

G2候选源码身份存于 [g2-files.json](g2-files.json)，本记录及文档不纳入自身hash。此候选只进入独立验收，不代表通过；后续阻断修复须产生新的候选hash及复验。

## G3 退回修复 WB-QA01..05

- QA01：覆盖分析必须完整且唯一列出快照内每个task，证据必须属于该task的fact.evidence；跨task、缺行或重复均降级确定性报告，保留工具事实。新增3项故障测试，专项 `pytest tests/test_workbench.py -q` 8通过。
- QA02：规则说明由仅hover的span title改成原生details/summary，Tab可聚焦，Enter展开、Escape关闭。
- QA03：fieldset与控件min-inline-size为0，max-inline-size100%，file输入固定width100%，修复320px原生最小宽越界；尺寸结果交浏览器复验。
- QA04：每主题保存完整需求草稿及非敏感选项（规则、上限、仅规划、参考/原样用途），刷新/切主题恢复，文件内容和file输入不持久化。Node实际函数测试 `tests/test_workbench_draft.mjs` 验证恢复、选项与主题隔离通过。

- QA05：上传无法解析/校验的ONNX返回明确400，清理新文件且保留旧引用，错误不含内部路径；invalid protobuf API测试通过。最终专项9pytest及Node草稿/语法检查通过。

旧候选身份保存在 `g2-before-qa01-04.json`，新候选为 `g2-files.json`。未重跑真实LLM/ATC，修复不改变既有模型和工具结果。新候选等待独立复验，不沿用旧版通过结论。

## 限制

- DSH正式挂载和领域API已接通；各角色仍用既有内部provider配置，不声称完成DSH模型provider桥接或复制宿主设置。在线配置保留既有诊断入口，工作台不保存凭据。
- Netron未支持外部权重兄弟文件的任意读取；解析失败保留下载。依赖缺失、DOT拒绝或模型过大均明确降级。
- 可信单用户开发部署，未加入团队身份/配额；无限模式、仿真/精度和自定义算子执行仍非目标。
- 最终真实模型解析、无外传网络观察、320px及完整故障路径需独立验收记录。

## WB-QA06 规则说明展开状态返修（2026-11-23）

规则details原先缺少稳定data-key，未进入既有toggle持久化。现仅补rule-help-{rule_id}键，并在初始化/切主题restoreDraft时读取已有会话展开记录。Node实际restoreDraft函数测试验证同主题恢复展开、另一主题无记录保持关闭，语法检查通过；不重跑LLM/ATC。原候选hash保存在g2-before-qa06.json，新候选g2-files.json。浏览器由协调者复验，独立验收agent额度受限，不能据此自签G3。

## WB-QA07 断连恢复提示返修

连接状态与消息来源分开跟踪。fetch拒绝及代理502/503/504标记断连；随后成功响应仅在当前消息仍是断连错误时提示“连接已恢复”，不清除表单/上传错误。Node实际函数测试覆盖断连→恢复、正常请求不清除上传错误，以及断连后出现新表单错误的保留。草稿测试和语法检查通过；未重跑真实LLM/ATC。新旧hash为g2-files.json与g2-before-qa07.json，等待协调者浏览器复验。
