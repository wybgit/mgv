# DSH 宿主与六阶段工作台：开发交接

日期：2026-11-26。当前开发 agent：`/root/finish_host`，接替因额度中断的 `/root/dsh_bridge_audit`、`/root/workflow_host_repair`。独立设计为 `/root/workflow_design`，设计见 design.md。本文是 **G2 候选交接，待独立验收**，不签 G3。

## 本次接替与文件范围

保留前序六阶段界面、同源固定代理、原生会话绑定及工具作用域修复。本人没有修改 Python 或验收记录，没有重启用户/QA服务，没有调用真实 LLM 或 ATC。

宿主实现：`integrations/dsh/index.js`、`session-bridge.js`、`domain-preset.js`、`client.js`、`proxy.js`、`dev.patch.yml`、`package.json`。前端：`harness/workbench/index.html`、`app.js`、`workflow-ui.mjs`、`style.css`（state.mjs既有投影保留）。测试：`tests/test_dsh_proxy.mjs`、`test_dsh_registration.mjs`、`test_dsh_session.mjs`、`test_dsh_tool_scope.mjs`、`test_workflow_ui.mjs`、`test_workbench_render.mjs`、`test_workbench_draft.mjs`；其余Node测试作为兼容回归执行。

## 首次失败与本次修复

| 问题 | 修复/自测证据 |
|---|---|
| 原生工具在preset可见、Agent后代不可见 | 保留前序agent/created注册领域工具、隐藏继承工具和guard。实际安装的DSH registry测试覆盖preset→Agent继承，Agent只能看到领域工具，shell/bash不可见。 |
| 同request_id不同正文直接返回旧回执；无效requirement_id落到最新需求 | 保存canonical fingerprint，重放同正文复用，改正文拒绝；旧缺指纹记录保守拒绝重放；显式不存在需求报错不转移。未确认admission保留unknown，不自动再次发送。 |
| 旧原生对话循环6次提交且context达到上限 | 安全只读解压旧会话，确认多次content被JSON字符串包装，被object schema拒绝，一次更换正文复用request_id又冲突。工具现显式支持对象或完整JSON文本，同一strict JSON解析后交领域服务校验；禁止双重编码、占位探测，改正文新ID。不是解析模型聊天伪执行工具。 |
| list/get工具返回整份project配置/历史，膨胀上下文 | list只返回id/title/创建时间/用例数；get默认需求、设计点、全部用例及独立结果投影，不截断用例；需要完整历史可detail=true。工具render使用紧凑JSON。 |
| 原生提交只回queued，容易重复提交 | submitDesign短暂查询真实operation，最多约1.9秒；就绪则返回实际终态和design_id/version，否则如实保留queued/running。提示completed后收尾，最多一次查询，校验修复最多一次。 |
| 原生角色无限追问/重试 | 受限preset使用公共agent/pre-step扩展点，单轮最多6步、每请求最多4096输出tokens；超限以明确MGV_NATIVE_STEP_BUDGET_EXCEEDED错误结束，不改DSH内核。 |
| 批量执行把202当完成，下条被busy拒绝 | 固定启动时campaign ID和待执行模型集合；逐条等operation终态再下发下一条，单任务终态失败仍继续其他独立任务；网络未知则停止避免重复下发。已有run即使results为空也不再次执行。 |
| 预算/续规划界面状态不正确 | 使用实际resource_budget_exceeded，明确管理员调预算后复用完整计划；needs_continuation显示partial/继续入口；源operation有continued_by后只显示已续接，不重复提供继续按钮，保留原片段。 |
| 分析降级被误称LLM判断和模型自评0 | 明确“LLM分析未完成/程序保底”及脱敏错误，降级不显示模型自评；单独分析操作驱动阶段进行中，下一步按实际前置条件展示。 |
| 用例输入主视图直接展示JSON | 以名称、形状、类型、范围定义列表展示，所有值escape；完整原始对象留在规格展开。 |

原生设计提示仅以当前campaign已关联用例去重，零新增引用task:<ID>。跨主题只作背景；证据真实性由领域服务校验，不能把其他主题的覆盖冒充当前任务完成。

## 自测

在仓库目录用WSL Node24执行：

```powershell
$tests = Get-ChildItem tests -Filter '*.mjs' | Sort-Object Name
foreach ($test in $tests) {
    wsl -d Ubuntu-20.04 -- /home/wyb/.nvm/versions/node/v24.22.3/bin/node "/mnt/d/wyb/mgv/tests/$($test.Name)"
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
git diff --check
```

结果：**10组Node全部通过，diff检查通过**。包括实际9工具定义schema编译、实际DSH工具scope、原生绑定/重放/正文冲突/不确定admission/跨绑定拒绝/归档错误、对象与JSON文本传输、真实终态回执、6步预算、流seq去重、两模型批量等待和终态失败继续、续规划新旧按钮及降级分析展示。

## G1交接覆盖与待验收

WF01/03/04/05/06/07/12：六阶段主体、结构化设计/用例详情、动作条件、版本归属、预算/续规划及产物回看均有实现；最终桌面、窄屏、编辑与刷新由ROOT真实操作后交独立验收。WF08/09：真实provider增量按seq合并，重放不重；来源明确区分worker和DSH原生会话；不以测试fixture声称新的真实流通过。WF10/11/13/14领域语义由Python开发交接，本人只保留UI映射、错误与ATC-only事实边界。

DS01/03：真实workspace/session创建绑定、归档错误、同源origin/source、服务端重新resolve绑定、受限工具与写入绑定检查均实现且有负向自测。DS02：前序真实工具作用域已修，但历史对话虽有一次import_design落盘，随后发生循环及截断，**不能作为最终正常原生角色链路通过**。需要ROOT重启最终QA候选，以全新主题/会话和小型Relu需求验证真实流、提交完整设计、实际终态回执与工作台返回，独立验收签署。

G2交接后本人停止写入候选。后续阻断由协调者退回修复；本记录不把历史自测/代操作冒充本人浏览器验收。
