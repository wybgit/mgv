# 编辑、回执导航与设计标记一致性返修

日期：2026-11-27。开发 agent：`/root/edit_ui_repair`。依据已交接G1及协调者退回的真实UI问题；本记录为G2，待独立验收，不自签G3。

## 首次问题与修复

协调者真实浏览器发现：编辑测试设计只修改objective，表单却连同id/batch_id/source/created_at/version等元数据提交，领域操作失败“无效设计patch”；UI在HTTP202时已关窗，用户难以发现失败。

- `workflow-ui.mjs`新增明确的设计/用例业务字段DTO。编辑器只展示可编辑字段；提交遇到只读或未知字段明确报错，服务端严格校验保持不变。用例同时可编辑结构化operators/point_ids/预期检查等业务字段，原模型、运行和分析不进入patch。
- `app.js`保存后等待实际operation终态；queued/running不会关窗，completed才关闭。失败保留内容并显示领域错误。保存时防重复提交和误取消；等待超限明确提示后台状态及输入保留。
- 回执返回原先只打开面板，可能落入无关主题。`client.js`从真实回执meta构造白名单project/task/stage目标，使用固定同源iframe路径；pending目标在未挂载时保留，每次导航有唯一身份，已挂载也能准确重载。工作台启动严格校验目标和用例归属，再选择对应阶段；成功后消费URL及pending目标，普通重开不重放旧来源。确认消息校验同源及当前iframe身份。经协调者补充授权，`index.js`的presentationMeta仅补真实args.task_id/action及实际结果引用，让尚queued的工具回执也能定向来源用例；未修改模型模板、宿主会话桥或权限。
- `[hidden]`明确隐藏，兼容草稿的旧planOnly字段不再因label样式而露出，与新版runMode重复。
- 经协调者明确授权的最小领域一致性修复：`validate_design`要求no_additional_cases若存在必须为bool，正数recommended_case_count与true标记冲突时拒绝。正数设计仍可带背景existing_evidence；历史设计不改写。

## 自测证据

`tests/test_workflow_ui.mjs`使用带完整不可变元数据的持久化记录核DTO，直接执行实际editForm handler，分别检查设计/用例的202等待、成功关闭、失败保留输入与错误。`tests/test_dsh_navigation.mjs`执行实际client contribution和app initializer，覆盖来源主题/用例、挂载前后、重复目标、可信确认消费、普通重开、非法标识及用例归属。`tests/test_zero_reuse.py`新增4种冲突/非布尔标记回归。

全套Python：72 passed in3.62s。全部12个`tests/*.mjs`脚本通过（含新增来源导航与另一开发的native模板检查），app/client语法检查通过，`git diff --check`通过。没有调用LLM或ATC，没有重启服务。

## 文件与交接

本次文件：`harness/workbench/app.js`、`workflow-ui.mjs`、`style.css`，`integrations/dsh/client.js`、`index.js`（仅回执meta），`harness/workflow.py`，`tests/test_workflow_ui.mjs`、`test_dsh_navigation.mjs`、`test_dsh_registration.mjs`、`test_zero_reuse.py`及本文。未修改session-bridge/preset或验收文档，未覆盖其他开发工作。

本人停止写入候选。待协调者更新散列、统一加载新候选，实际复验设计/用例保存及跨主题回执返回，再由独立验收agent判断G3。
