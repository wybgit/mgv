# 原生设计模板溯源：开发补充

日期：2026-11-27。开发 agent：`/root/native_template_trace`。依据 G1 的“每次调用记录模板版本”和独立验收 `/root/release_acceptance` 提出的缺口，完成最小补齐；本记录为 G2 交接，待独立验收，不自签 G3。

## 问题与变更

此前 native 设计 prompt 硬编码于 session bridge，派发只保存请求正文指纹，无法追溯实际角色模板。仅根据“同需求存在旧派发”回填模板会误标手工对话，因此不采用隐式关联。

- `integrations/dsh/native-design-template.json`：固定 `mgv.native-design` / `1.0` 模板。模板保留当前受限设计规则，加入明确的 `dispatch_request_id` 引用。
- `integrations/dsh/native-template.js`：单次占位替换生成真实 prompt；模板散列覆盖静态资产和实际设计 schema，`prompt_sha256`覆盖实际发送文本。需求中的占位字样不会被再次解释。
- `integrations/dsh/session-bridge.js`：真实派发记录保存模板 ID/version/hash 与实际 prompt hash。原生设计提交只有显式引用匹配当前绑定、需求和已接受设计派发，才把该派发的模板元数据关联到 source；无引用的手工/旧会话提交标记 `template_tracking:untracked`，不伪造使用过模板。未知、错误需求、讨论派发或未确认派发引用会拒绝。
- `integrations/dsh/index.js`：`mgv_submit_design` 增加可选 `dispatch_request_id` 参数，兼容没有该字段的旧调用；对照 prompt 明确填写。
- `tests/test_native_template.mjs`：覆盖静态 schema/模板身份、不同运行输入的 prompt hash、单次替换、持久派发重放不重复、真实提交来源、手工非归因、未知/错误/未确认/非设计引用拒绝。

没有修改 Python、前端 app、既有产物或验收记录，没有重启任何服务或调用模型。旧记录不被追补不存在的模板元数据。

## 验证与交接

针对检查均通过：`node tests/test_native_template.mjs`、`node tests/test_dsh_session.mjs`、`node tests/test_dsh_registration.mjs`（实际9个工具 schema 编译）。相关文件 `git diff --check`无错误。

候选文件为上述五个运行/测试文件及本记录。协调者需更新最终候选清单，重启隔离宿主后进行带派发引用的真实原生提交，并由独立验收核对 dispatch/source 的模板和 prompt 散列相同。本人 G2 后停止写入，不将自测当真实模型复验。
