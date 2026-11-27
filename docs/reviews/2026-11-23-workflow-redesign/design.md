# 流程工作台与 DSH 协作：设计交接

- 状态：G1 设计已交接；未开发、未验收。用户已确认“工作台＋关联对话”，保留默认自动贯通，可选择分步。
- 设计 agent：`/root/workflow_design`。日期：2026-11-23。
- 用户目标：从需求形成专业、可编辑、可分步执行的泛化验证流程；引入独立测试设计、用例模板和真实流式；让 DSH 承担原生 AI 协作；排查模型生成成功率。
- 基线：`1f7107118d36cd315ed66bfaa111e17c3f15457d`。本文件只提出设计，不修改运行实现。

## 当前事实与问题

当前工作台已有用例表、资源预览和 LLM 调用抽屉，但主区仍同时承载需求表单、用例、详情与归档。`Service.plan()` 直接返回 `tasks/coverage`，然后把同一规划结果存成 test-design.json；这不是独立的结构化测试设计阶段。`start()` 只执行全部 planned 用例，`execute()` 绑定模型生成、转换和末尾分析，不能独立下发三个动作。生成数量来自前端 limit，服务强制拒绝超过 limit 的输出。`_llm()` 完整读取响应 JSON，`events` 返回调用快照且标记 streaming=false；当前没有真实 token 流。

生成实际使用 `IR_GUIDE` 的短 Relu 示例和从标题/spec按英文算子名筛出的 schema（最多16个），不是可版本管理的测试设计/用例/DSL三类完整模板链。是否与上游 onnx2json 的具体模板一致，需对原目录逐项审计，不能凭字段相似宣称已用其模板。协调者调查当前4个实际task：3个首轮valid，1个Conv连续3次输出空间计算错误；[7,9]输入、k5/s2/p1正确输出为[3,4]，却写成[2,3]，finish_reason=stop，该例不是截断。此小样本不能外推整体成功率；需从原始响应、finish_reason、校验错误及尝试记录分类，区分提示词/截断、DSL错误、意图审查误拒、ONNX错误、环境错误与目标工具拒绝。

## 推荐的产品结构

按用户确认采用“双入口、同一事实源”：**工作台管需求、版本、用例、任务下发与报告；DSH 工作区对话管设计讨论、模型输出、解释和继续协作。** 详细证据仍能在工作台直接查看，不能强迫用户翻聊天找模型或工具日志；聊天文本也不充当唯一业务数据库。

一个泛化任务关联一个用户选择的 DSH workspace 和一个主对话；独立用例按需要关联子对话，首期不默认每用例创建多个角色对话，避免会话数量失控。持久保存 campaign_id↔workspace_id/session_id，task_id↔session_id/turn/request_id，可从工作台跳转对话，从工具结果回到具体用例。会话丢失/归档时领域记录仍有效，允许重新关联；不伪造旧对话。

工作台采用主题列表与单个流程工作区。顶部只保留主题、当前阶段、运行/异常摘要；中部六步导航：**测试需求 → 测试设计 → 测试用例 → 模型与执行 → 用例分析 → 测试报告**。每次只展示当前步骤正文，右侧可开上下文检查器/过程抽屉，不重复堆放所有交付内容。步骤可回看，并非一次性向导；显示“未生成、草稿、已生成、执行中、需更新”等事实状态，而非强制线性完成率。

| 步骤 | 主要内容 | 核心动作 |
|---|---|---|
| 测试需求 | 验证目标、边界、参考模型、选中规则、环境能力；自然语言为主 | 保存需求修订、生成测试设计 |
| 测试设计 | 测试范围、覆盖维度/测试点、约束、判定依据、排除范围、未知和数量理由 | 查看/编辑设计、重新生成设计、由本设计生成用例 |
| 测试用例 | 用例表与覆盖测试点映射；明确模型规格及预期判定 | 查看用例详情、编辑未执行版本、单独生成模型、选择用例执行 |
| 模型与执行 | 选中用例的DSL/ONNX/输入、验证阶段、逐工具运行和日志 | 生成模型、校验模型、执行该用例；批量操作必须显示所选集合 |
| 用例分析 | 独立工具事实、LLM证据判断、缺失证据及建议 | 分析该用例、重新分析形成新版本、到对话继续排查 |
| 测试报告 | 固定快照的需求→设计点→用例→结果→分析；未执行和缺口 | 生成快照报告、下载、按缺口追加需求 |

用例详情有独立地址/稳定 task ID（嵌入宿主时可由状态路由表达），展示来源设计版本、规格、模型版本、每个执行与分析版本。列表点击整行或标题进入详情；返回列表保留筛选、滚动与选中。文案动作具体，如“生成测试设计”“生成本用例模型”“执行本用例”“分析本次结果”；原始字段、长说明和环境高级项放详情/帮助。图标有可访问名称，不能靠悬浮才能理解操作后果。

## 结构化模板与模型可靠性

新增版本化提示词资产，至少四类：测试设计、用例生成、DSL模型生成、证据分析。模板有 template_id/version/hash、system、输出schema、必要输入和示例；每次调用记录使用的模板/模型/参数/输入引用。用户可以编辑本任务的模板覆盖副本，保留原模板和覆盖来源，不允许模板产生任意shell或执行Python。全局模板管理可后置，但不可继续将所有规则塞入一条不可追溯字符串。

测试设计建议schema：design_id/version、requirement_revision_ids、objective、scope、constraints、tool_capabilities、coverage_dimensions、test_points（point_id、intent、variation、risk/rationale、expected_evidence）、exclusions、open_questions、recommended_case_count及数量理由。用例建议schema：case/task_id、design_id/version、point_ids、title、purpose、preconditions、model_spec（opset、nodes/edges、inputs/outputs、shape/dtype/range、参数/权重约束）、input_strategy、tools、expected_checks、bug_signals、limitations。用例条数由AI解释，不由用户填写上限。

DSL生成只消费冻结的单用例规格和目标算子schema，保留现有IR字段与opset13；使用单算子、级联、分支/多输入的有效最小示例及明确属性类型/权重规则。先完整接收结构化输出并校验，未完成流绝不能运行。检查生成端和构建端契约对齐，核对 schema选择与case目标中的算子列表，不仅用自由标题正则猜算子。生成失败日志保留原输出、finish_reason、parse/schema/shape/intent各类错误。合法模型的ATC失败不得回炉改图。

“AI自主数量”不等于无限资源。移除用户表单limit及提示词“最多limit项”；服务保留管理员资源预算（token/任务/耗时/队列），与用例设计数量分离。超预算或响应截断时记录已完成设计点与续规划cursor，显式生成多段计划并汇总、去重；不得静默slice、丢掉用户枚举点或将截断JSON当完成。全自动执行仍只在完整、通过结构校验的有限计划形成后开始。预算触发时呈现“尚未规划完成/需继续”，不能假称已覆盖全部需求。

## 分步动作、版本与失效

领域服务新增明确命令：generate_design(requirement_revision)、revise_design(base_version,patch)、generate_cases(design_version)、revise_case(base_version,patch)、generate_model(task_version)、execute_task(task_version,model_version,tool_snapshot)、analyze_run(run_id)、generate_report(snapshot)。每个动作返回operation_id与实际状态；支持幂等请求ID和版本冲突提示，防止双击/重连重复执行。前端按钮禁用条件由领域能力返回，而非只依赖DOM。

按用户确认，默认贯通保留为便捷动作，内部顺序调用同样阶段命令；用户随时可选择仅设计、仅用例、仅模型、单独执行或分析。缺模型点击执行时应清楚显示将先生成，或要求先生成；不得暗中执行额外阶段。已完成工具验证不能通过普通“执行”按钮无提示重复运行。

需求/设计/用例/模型/工具运行/分析/报告均不可原位覆盖。未执行用例编辑也产生修订；运行中的输入冻结，编辑派生后续版本，不修改正在运行内容。设计变更后旧用例标为“基于旧设计”，保留有效历史；需要更新时生成新用例版本并标注替代关系。用例规格变更后旧模型及下游结果标记“针对旧版本”，不能套到新规格。分析重做不再跑ATC，生成新的analysis_id并引用同一run。已有合法模型失败现场与旧分析全部保留。

旧数据读取兼容schema1.0：已有batch规划导入为legacy design视图，标注“历史规划，缺结构化设计字段”，不能AI补写后冒称原始设计。旧task/result原ID与路径不变；新增关系字段按需写schema2.0投影。迁移可重复运行、先备份、不得覆盖原始artifact。

## DSH 接入可行性与边界

本机固定DSH0.2.2-rc.5 SDK源码已核对：`dsh-api-session-controller/src/index.ts`有create（约307行）、prompt（约468行）、follow（约610行）；types.ts的SessionCreateRequest支持workspaceId或cwd和agentPreset，SessionPromptRequest支持requestId/sessionId、queue|steer、content；follow返回AsyncIterable。`assistant-stream.ts`处理真实start/chunk及index，维护重连baseline。`dsh-api-workspace-controller/src/types.ts`提供WorkspaceView/path/sessionIds及workspace创建契约。当前mgv插件仅inject tools/webServer/connection，未调用以上服务。

这些证明“工作台下发到原生对话、利用宿主真实流与工具调用”有可用契约基础，不证明插件已可直接从iframe调用内部对象。需要在宿主插件中显式inject/注册受限业务RPC，并由原生client contribution导航到关联会话；iframe最多通过固定同源、类型化桥请求。不能用window.parent任意脚本、patch DSH内核或假定未经验证的会话URL。所有动作校验campaign/session/workspace绑定与宿主授权。

推荐分期：A先分离领域阶段与版本、模板、单用例操作和真实provider流；B接入原生会话创建/关联/跳转及结构化工具呈现，试点一个设计/用例生成角色由DSH模型服务执行；C其余角色逐步迁移宿主provider，保留独立provider供诊断。每期清楚标记哪些角色流来自DSH、哪些来自worker。不能为“看起来原生”复制模型设置、把完成文本逐字播放或向聊天注入虚构工具调用。

真实流式：provider返回文本增量→call事件seq落盘→SSE或等价增量传输→UI追加；包含call/task/role/attempt、delta、结束原因与错误。支持Last-Event-ID/从seq恢复，不重复拼接；流中断保存partial输出并明确失败/可续读，不启动DSL构建。API无stream支持时显式降级为等待完成，不伪造stream。只展示API公开的输出/摘要，不承诺隐藏思维链。使用DSH原生对话时直接沿用宿主流，领域校验结果通过真实工具回执关联。

## 验收标准

| 编号 | 优先级 | 标准 | 检查方法 | 必需 |
|---|---|---|---|---|
| WF01 | P0 | 六阶段导航每次只呈现当前阶段主体，前后阶段可回看，关键操作有明确条件 | 真实DSH桌面/窄屏逐步操作与键盘检查 | 是 |
| WF02 | P0 | 需求先生成独立结构化设计；未生成用例前不存在新task/model/toolrun | API/落盘/页面三方检查 | 是 |
| WF03 | P0 | 用例由指定design版本生成，结构字段及point映射完整；模板版本可追溯 | 校验schema与请求artifact | 是 |
| WF04 | P0 | 单用例生成模型不运行工具；单用例执行不动其他用例；单次分析不重跑ATC | 至少2条用例，跟踪run和artifact数量 | 是 |
| WF05 | P0 | 完整自动模式使用相同阶段命令，默认与仅设计/仅用例选项行为清楚 | 按已确认默认策略跑状态迁移 | 是 |
| WF06 | P0 | 编辑产生新版本并标注旧下游关系；运行中输入不可改变，旧失败不丢失 | 修改设计/用例并核对hash与历史引用 | 是 |
| WF07 | P0 | 用户不填用例上限，AI给数量与理由；预算/截断明确续规划不静默截断 | 需求明确枚举多点、模拟截断/预算路径 | 是 |
| WF08 | P0 | LLM增量来自真实provider，首增量在完成前可见、结束后最终结果一致 | 真实API或协议可控流测试+宿主实际观察 | 是 |
| WF09 | P0 | 流中断/重连不丢不重、不执行partial JSON，不泄露凭据 | 断流、Last-Event-ID、脱敏检查 | 是 |
| WF10 | P0 | 生成失败按类别/attempt/finish_reason归档；修复只处理模型错误 | 真实历史统计+代表性失败重放 | 是 |
| WF11 | P0 | DSL提示词与build契约一致；单算子/级联/分支输入结构均通过严校验 | 固定离线语料及独立ONNX检查；真实LLM另记样本 | 是 |
| WF12 | P0 | 完成任务详情能定位设计、用例、模型、工具日志、分析，不靠聊天记忆 | 真实用例点击回看及重启 | 是 |
| WF13 | P0 | 旧数据保持ID/路径/hash；缺新结构字段显式legacy/unknown | 旧QA目录只读导入与迁移重复执行 | 是 |
| WF14 | P0 | SS928只ATC、工具事实与LLM判断分离；合法模型失败不改图 | 工具失败/分析失败路径检查 | 是 |
| DS01 | P0/B期 | 工作台可创建/关联并打开真实workspace对话，保存绑定；普通点击不重复创建 | 本机固定DSH真实宿主操作与重启 | 是 |
| DS02 | P0/B期 | 原生对话实际使用宿主模型与真实流，工具结果关联领域ID；无伪造历史 | SDK请求/会话日志/领域artifact一致性 | 是 |
| DS03 | P0/B期 | 绑定与权限校验、归档/不存在会话错误明确，不开放任意主机执行 | 负向路由测试与真实宿主复验 | 是 |

## 开发任务单与待定项

用户已确认主入口与默认模式，常规布局与schema不新增审批。G1由协调者确认范围后，分配独立开发；验收agent不得与开发复用身份。当前实施范围为A与B接入（DS01..03均为本轮必需），C全角色迁移可后续；若宿主角色迁移未完成必须标识worker调用，不伪称其输出在原生会话中实时产生。

建议文件拆分：领域设计/用例版本与动作模块；prompt资产/registry；provider streaming与事件存储模块；workbench按阶段的组件和状态模块；DSH原生bridge单独插件模块。先冻结对象/状态与迁移，再API，再UI；不要继续把所有逻辑加进service.py和app.js。测试按WF04/06/07/09/13等实际风险设计，不能只对照HTML字符串。独立验收读取实际候选、实际测试和真实DSH行为。

### 可并行文件所有权与实施顺序

1. 领域开发负责新增 `harness/workflow.py`、`harness/prompts/`、`harness/llm_stream.py`（具体命名可等价）以及service/web/workbench_api/pipeline/storage和Python测试；独占这些文件。先交付版本化design/case/model/run/analysis契约、逐动作API、事件流和迁移，再实现；模型Conv shape示例必须加入确定性shape推导与原错误反馈，禁止静默改输出图。
2. DSH/前端开发负责 `integrations/dsh/*`、`harness/workbench/*` 及Node测试；不得同改service.py/web.py。先基于契约实现六阶段UI、单用例动作、真实流订阅和native session桥；桥在DSH服务端处理workspace/session，UI不得持有宿主凭据。现有proxy允许路径和SSE响应需按新契约维护，不开放通配代理。
3. 公共契约由领域开发写 `docs/API.md` 与数据schema并先向DSH/前端开发发冻结版本；新增路由一览/响应示例/事件序号定义必须明确。两人有冲突由协调者解决，禁止互相覆盖工作区。
4. 独立验收在两项G2之后检查WF01..14和DS01..03；先跑有意义离线状态/协议/权限检查，再真实DSH操作及一条真实LLM逐步/贯通路径。ATC沿用已固定环境，需要真实运行时单独记录，不能mock宣称通过。

### 调查补充（交接冻结）

已读取同工作项 generation-audit.md（/root/generation_audit）。确认当前未加载上游模板，ONNX→JSON为本地编解码；上游“适当opset”、CASE首尾标记与Online输入说明不能直接复制。最近4条75%只是此主题小样本；合计8条含1网络/中断和1未执行，须分母分离。Conv三次同错应通过previous_ir+字段定位+确定性shape说明反馈修复。真实schema误命中Size来自kernel_size，结构化算子清单必须替换全文正则截取。

DSH审计agent /root/dsh_bridge_audit 另核实browser SDK：ctx.sessions.create支持workspaceId|cwd；ctx.sessions.retain/using（不是withSession）且await reference.ready后可用binding.session.prompt；ctx.uiWorkspace.openSession(id)可导航原生对话；startSession只填草稿不等同发送。workspaces.create要求已存在目录。原生工具卡片可用tool.call.toolview与output.presentationMeta，不需复制完整聊天UI。开发以审计报告和本机精确版本契约为准，不根据本设计伪造函数参数。
