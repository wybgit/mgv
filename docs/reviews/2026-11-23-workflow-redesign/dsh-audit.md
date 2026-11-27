# DSH 原生协作接口审计

日期：2026-11-23。研究/后续宿主开发 agent：`/root/dsh_bridge_audit`。只读核对本机固定 DSH 0.2.2-rc.5 安装源码，未调用模型或工具。本记录是可行性证据，不是已实现或验收结论。

## 结论

“工作台管理泛化任务＋关联DSH工作区对话”可实现。工作台仍保存结构化需求、设计、用例与工具事实；DSH承担真实对话、流式模型输出和工具调用。当前iframe只有main/sidebar slot与6项领域工具，尚未调用会话/工作区/原生工具呈现接口。

以下路径以 `/home/wyb/.nvm/versions/node/v24.22.3/lib/node_modules/@deepseek-ai/dsh/node_modules/@deepseek-ai/` 为根。均为已读取真实源码，不是猜测端点。

| 能力 | 公开接口与源码 |
|---|---|
| 创建真实workspace | `dsh-api-workspace-controller/src/client/service.ts` 的 `IWorkspaces.create({path})`；对应Host `workspaceRegistry`，已有目录持久注册，workspace不是任意前端标签。 |
| 创建会话 | `dsh-api-session-controller/src/index.ts` 的Host `sessionController.create(request)`（约307）；`types.ts` 的 `SessionCreateRequest` 支持workspaceId或cwd（二者不可同时给）、agentPreset。 |
| 会话原生发送 | 同文件 `sessionController.prompt(request,signal)`（约468），request含sessionId/requestId、queue或steer、content。返回accepted仅表示进入inbox，不表示角色任务完成。 |
| Client会话管理 | `dsh-api-session-controller/src/client/contract/sessions.ts` 的 `ISessions.create/retain/using`；retained reference须await ready，借用 `binding.session`，用完release。不是`withSession`。 |
| Client发送与草稿 | `client/contract/session.ts` 的 `ISession.beginSubmission/prompt`；`dsh-client-ui-conversation/src/client/contract/input.ts` 的 `SessionInputResolver.requestDraftInitialization(binding,{prompt,whenDraftExists})`，初始化草稿不发送。 |
| 原生导航 | `dsh-client-ui-workspace/src/client/navigation.ts` 的 `ctx.uiWorkspace.openSession(id)`；`connectWorkspace/startSession/openWorkspace`。`startSession`可初始化prompt，尊重keep/append/replace。不可猜测会话URL。 |
| 布局切换 | `dsh-client-ui-layout/src/client/service.ts` 的 `ctx.layout.selectPanel(id|null)`；`null`返回conversation。会话选择由uiWorkspace拥有，layout不拥有会话。 |
| 原生工具卡片 | `dsh-client-ui-tool/src/client/contract/slots.ts` 的 `tool.call.toolview` 是session-scope keyed slot，key为准确工具名，phase为preparing/start/result。未知工具退回通用卡片。 |
| 持久工具展示元数据 | `dsh-tools/src/contracts.ts` 的 `ToolOutputDefinition.presentationMeta(args,value)`；返回结构化JSON作为tool/result meta，和模型可读render分开。不能伪造tool/result或把后台日志当已执行工具。 |
| 宿主模型流 | `dsh-llm/src/index.ts` 的 `ctx.llm.stream(GenerateOptions): AsyncIterable<StreamChunk>`；`types.ts` 的chunk包括text-delta/reasoning-delta/tool-call-delta/usage/finish。辅助调用不会自动进入聊天记录；需要经真实session/agent循环或专门事件投影。 |
| 受限agent preset | `dsh-agent-preset-registry/src/definition.ts` 的 `PresetDefinition{id,name,plugins}`，`agentPresets.register`；`dsh-agent-preset/src/index.ts`为声明式配置注册。应使用专用preset只装领域工具，不能继承任意shell后仅靠提示词禁止。 |

## 最小桥接方案

1. Host插件显式inject `sessionController/workspaceRegistry`，注册固定认证同源业务路由，校验真实campaign和选定workspace；服务端创建并持久记录campaign↔workspace/session映射。按campaign串行化创建、使用幂等request_id，拒绝客户端任意提供旧session_id进行重新绑定。
2. Client contribution显式inject `uiWorkspace`，用固定消息协议接收iframe的“打开已绑定会话”。校验source是自身iframe、origin同源、消息类型白名单。Host返回sessionId后调用uiWorkspace.openSession，不能任意执行parent脚本或拼URL。
3. 用户从工作台明确下发设计讨论/用例分析等动作，Host构建含campaign/task/version和业务命令的prompt，经sessionController.prompt加入真实对话。无需复制宿主输入框或模型配置。
4. 为角色迁移试点，设计者由DSH原生模型生成，调用真实 `mgv_submit_design` 工具把结构化结果交领域服务校验并版本落盘。模型失败/未调用工具时保持未提交，不以聊天段落冒充设计完成。工具回执返回design_id/version/校验错误，原生toolview提供“回工作台查看”。
5. 其余生成器仍由worker调用时清楚标识来源。worker真实provider delta可在工作台看，但不能把其文本逐字播放到DSH并宣称是宿主流。逐步迁移各角色，领域服务负责版本、前置条件、执行与分析事实。

## 安全及行为限制

`sessionController.prompt`源码默认以user source记入消息；自动通知不应伪装用户请求。派发应来自用户明确操作，用业务前缀说明工作台下发。后台完成通知宜用领域工具查询/明确组件，不制造用户发言。

SessionController公开Host方法会跳过浏览器RPC入口的资源解析，因此固定Host HTTP桥必须自行执行DSH admission、campaign存在和绑定校验，不可把任意session转发暴露给iframe。必须遵守信号取消和幂等；DSH对话取消不等于领域Docker取消，不能混淆。

仅移除iframe不会自动得到DSH能力。原生导航、专用preset、结构化工具回执和provider一致性才是整合点；领域数据不迁成聊天唯一真相源。上述接口仍需真实宿主集成验收；未启动新会话、未调用LLM、未声称流式已跑通。
