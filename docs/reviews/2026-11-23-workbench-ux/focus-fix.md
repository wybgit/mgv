# 预览关闭焦点修复：开发补充

日期：2026-11-23。开发 agent：`/root/ux_focus`。范围遵循已交接设计 UX-AC10/11；不改变接口或领域行为。本记录为开发自测，独立验收待验收 agent 复验。

## 问题与变更

协调者在真实 DSH 验收中发现：打开用例概览中的日志证据预览，轮询重绘详情后关闭，原按钮已经脱离 DOM，焦点回退到无关的 LLM 过程按钮。

- `harness/workbench/app.js`：给分析证据按钮补充由 task ID、文件和行号组成的稳定 focus key，供现有焦点恢复逻辑定位重绘后的原证据；打开预览/抽屉时记录主题身份。若主题已经切换，不解析旧主题的触发器，回到当前主题“生成/补充用例”入口。
- `tests/test_workbench_render.mjs`：覆盖重绘后返回相同证据、跨主题不误定位、未重绘时返回原按钮，以及分析证据实际输出稳定 key。

## 自测与交接

以下均通过：`node tests/test_workbench_render.mjs`、`node tests/test_workbench_state.mjs`、`node tests/test_workbench_draft.mjs`、`node tests/test_workbench_connection.mjs`、`node tests/test_dsh_proxy.mjs`、`git diff --check`。

未重新调用 LLM 或 ATC。真实 DSH 跨轮询开关日志预览仍由协调者观察、验收 agent 独立判定。无后端或安全策略变更；保留所有现有未提交改动。
