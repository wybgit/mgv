# 流程工作台重设计：独立验收

日期：2026-11-23。验收 agent：`/root/workflow_acceptance`。基线 `1f7107118d36cd315ed66bfaa111e17c3f15457d`。依据本目录 design.md（G1，/root/workflow_design）。

当前状态：开发进行中，尚未收到 G2 候选。本文为验收预检，未检查待交付实现，不构成通过。验收者不修改生产实现。

## 预检与证据要求

| 标准 | 当前结论 | 待提供/独立核对的证据 |
|---|---|---|
| WF01 六阶段导航 | 未验证 | 真正 DSH 插件逐阶段展示、桌面/窄屏无页面横溢、键盘与返回保留 |
| WF02 独立设计 | 未验证 | 仅设计 API/页面操作后，落盘 design 存在但 task/model/run 数量均未增加 |
| WF03 设计到用例与模板 | 未验证 | case 来源 design_id/version、point映射、完整字段及 prompt id/version/hash |
| WF04 独立动作 | 未验证 | 至少2用例，分别单独生成模型、执行、重新分析，各次 artifact/run/analysis 数量差异 |
| WF05 默认贯通/可分步 | 未验证 | 端到端使用同组阶段命令；仅设计/仅用例不生成下游资源 |
| WF06 编辑版本与下游旧版本 | 未验证 | 修改设计/用例、版本冲突和运行中冻结；旧模型/日志/失败的hash不变 |
| WF07 AI自主数量 | 未验证 | UI/API不强制用户limit；枚举需求、超预算/截断呈现未完和续规划，绝不silent slice |
| WF08 真实增量 | 未验证 | provider可控增量在结束前可见，真实宿主观察；最终拼接等于持久化文本 |
| WF09 断流重连安全 | 未验证 | last-event-id重放无丢重、partial不可执行、敏感内容脱敏 |
| WF10 失败分类与修复 | 未验证 | 历史Conv错误回放、分类/finish_reason、原IR与结构化反馈、网络不计模型修复 |
| WF11 DSL契约 | 未验证 | 单算子/级联/分支离线语料及严格ONNX检查，schema不误注Size |
| WF12 详情可追溯 | 未验证 | 用例详情关联设计/模型/运行/分析，重启后证据回看 |
| WF13 历史兼容 | 未验证 | 旧数据只读投影legacy，ID/路径/hash保留，重复迁移不覆盖 |
| WF14 ATC与事实边界 | 未验证 | 合法模型ATC失败模型不变、分析失败保留结果、仿真精度未执行 |
| DS01 原生会话与持久绑定 | 未验证 | 真DSH创建/关联/打开workspace会话，重复点击不重复创建，重启后绑定仍在 |
| DS02 宿主模型与工具回执 | 未验证 | 一个角色真实宿主模型流与会话记录、领域ID相符；不是转贴worker文本 |
| DS03 权限/错误边界 | 未验证 | 未授权/跨绑定/归档/缺失会话负向检查，无任意主机/脚本执行入口 |

## 重点负向检查

- 重复 request_id 不能重复创建 operation/task/model/run/analysis；不同请求复用同key但不同内容需明确冲突。
- 输入 base_version 已过时应拒绝，不能覆盖新版本；运行输入冻结；普通执行不得重跑已验证同版本。
- stream没有结束标记/JSON不完整/finish_reason length，不得提交完整设计或构建模型；重连不能重复delta。
- 并发/重启后操作不能永久running或将未完成产物视为成功。
- DSH会话绑定不可由任意iframe消息伪造；检查同源、来源窗口和受限action；workspace路径不得成为任意执行路径。
- 仅设计和仅模型行为要由领域API保证，不能只靠按钮文字；分析重做不运行ATC。

## 最终门禁

G3未签署。所有WF01..14及DS01..03为必需项；首次失败与复验均保留，未验证不能记为通过。真实浏览器如由协调者代操作，记录操作者、步骤和实际观察，再结合独立源码/测试判断。

## 协调补充：重复覆盖零新增

协调者通知：保留既有R03语义。重复需求可形成recommended_case_count=0的完整设计，说明已有用例/证据与零新增理由；用例结果为cases=[]且不生成模型/调用ATC。此项需要负向/回归检查，不能为了非空数组强行生成重复用例。该补充不冒称原设计agent重新签署。

## 开发期真实流补证（待G2复核）

协调者/root代操作，QA DSH3081/worker8601，主题`2d2afac7dd184ce4af0625f5f61b4dae`执行仅设计。调用`0cd4bb30...`仍running时接口已有106events（105 output_delta），design/task均0；浏览器抽屉可见objective/scope/constraints/coverage_dimensions的真实部分JSON到半行，未将partial提交。此为候选行为观察，尚待最终收尾与G2版本核对，不提前判WF08/09通过。原生会话作用域问题正在开发返修，DS标准尚未通过。

## 2026-11-24 验收角色接替与第一轮独立检查

原验收 `/root/workflow_acceptance` 因使用额度中断，没有签署 G3；由 `/root/workflow_review_final` 接替。保留上述预检与真实流观察，不将前任身份或前轮验收结论转为本轮通过。当前宿主返修由 `/root/workflow_host_repair` 承担，领域返修由 `/root/workflow_domain_repair` 承担；验收者未修改生产文件。

本次独立运行 Python 全套得到 `48 passed in 3.07s`；9个 Node 脚本均通过（proxy、真实defineTool注册编译、session/preset边界、呈现、连接、草稿、焦点、state、workflow UI）。这些是修复前候选检查，不能代替最终 G2 散列冻结或真实宿主门禁。

### 独立发现并退回开发的阻断

| 编号 | 首次可复现观察 | 影响标准 | 状态 |
|---|---|---|---|
| WF-QA01 | `revise_case` 使用合法旧用例，patch 为 `model_spec:{opset:14}, point_ids:["not-a-point"], operators:["InvalidOperator"]`，操作仍 completed 并保存新版；只校验title/intent/spec。 | WF03/WF06/WF11；编辑不能绕过opset13及设计来源契约 | 开放，已交领域开发 |
| WF-QA02 | 先demo生成设计、冻结batch.mode=demo，再将全局settings.mode改llm，随后cases操作调用provider并失败；选择分支使用当前config.mode而非原批快照。 | WF03/WF05及配置快照语义 | 开放，已交领域开发 |
| WF-QA03 | 外层design(mode=cases)的cases阶段返回第一个测试点且complete=false，操作needs_continuation；continue实际再次调用design，再调用cases且未携cases上下文。design数量2→3，第二段未与首段合并，最终failed数量不一致。 | WF07/WF09；续规划须保持原设计和正确阶段 | 开放，已交领域开发 |

上述使用独立临时Store及可控provider重放，不调用真实LLM或ATC。临时重现脚本保存在ignored `data/acceptance-domain-probe.py`，只用于检查，不作为产品代码或永久测试。开发需补正式回归测试，完成后由验收者复验；不得删除首次失败记录。

当前仍 **G3未通过/未签署**。ROOT提供的新模型、执行与原生对话行为证据将在最终候选冻结后逐项核对，不能把正在返修的DS02当完成。

### 独立真实产物核对（2026-11-24，尚非最终候选签署）

本人只读检查隔离目录 `workflow-qa-20261123/projects/2d2afac7dd184ce4af0625f5f61b4dae`，并通过8601读取领域事实：Conv→Relu用例`b4c5dfc5452f4376b7bf9767dae5229d`已有1次模型尝试、1模型版本、1工具运行；Add用例`2c767c72f1e34d3491f64681da2d819f`仍planned，尝试/模型/运行/分析均0。对真实ONNX另行执行`onnx.checker.check_model(full_check=True)`通过，节点为Conv/Relu、输出[1,2,3,4]，SHA256 `f9ee799a97d8c1e42dbb25721bb5bbd84bee434681b0ebe83c1a85b0f5aa87db`。

核对真实events.jsonl：design的287个output_delta、cases的418个、generate的65个均按seq拼接后与相应response.txt完全相等；analysis及intent-review也一致。该检查结合协调者此前“running且0design/0task时UI已有部分输出”的代操作，支持真实流事实，但最终代码仍待冻结。

协调者提供单用例操作观察：仅模型后为model_ready、无工具/分析；单独执行生成真实OM7322字节，转换通过且精度not_run；分析首轮无效JSON降级后保留版本，重新分析形成第二分析版本，runs仍1且另用例未执行。分析降级界面误称模型自评已退宿主开发，未将降级当成功LLM判断。

### 领域返修复验（2026-11-24，待最终散列冻结）

`/root/workflow_domain_repair`交付返修后，本人重新运行相同独立临时重现及全套Python：**57 passed in 3.35s**。WF-QA01的非法用例修订现failed，原用例/文件未改且未创建非法版本；WF-QA02原demo快照在全局切llm后cases仍完成且provider调用0次；WF-QA03续规划调用顺序现为design→cases→cases（最后含前段上下文），不重新生成设计，design数量保持2且操作completed。

独立源码复核还确认：预算触发有独立resource_budget_exceeded；预算不变时continue拒绝且不新operation/LLM，调整足够后复用保存完整cases；JSON截断的partial_text与已完成结构段分开，残缺文本不提交。正式新增回归包括auto/cases外层续、预算恢复、四种非法编辑、设计与用例快照、跨截断进度。上述三项已有修复复验事实，最终关闭需与候选散列一致。

宿主开放项仍有：native角色真提交及回执、dispatch正文幂等冲突、显式无效requirement不得静默切换、未完成规划UI及降级文案的最终候选复验。没有据此提前签署G3。

## 2026-11-26 独立验收接替与候选复核

由 `/root/finish_acceptance` 接替独立验收；前任 `/root/workflow_review_final` 因使用额度中断，未签 G3。本验收者未修改生产文件。宿主由 `/root/finish_host`、领域补充由 `/root/finish_domain` 继续返修；仅本文的记录由本人维护。

独立重新运行 Python 全套：`57 passed in 3.59s`；遍历 `tests/*.mjs` 的10组 Node 检查全部通过。该版本仍在开发，尚未冻结散列，测试结果不等于完整门禁通过。

只读核对既有真实产物：`b4c5dfc5452f4376b7bf9767dae5229d` 的 ONNX 927字节，SHA256仍为 `f9ee799a97d8c1e42dbb25721bb5bbd84bee434681b0ebe83c1a85b0f5aa87db`；OM 7322字节，SHA256 `997733ad19292e9d55caa0579b5af7c18dedb168120ad68dea023fc1dc746dd0`。任务仍1attempt/1run/2analysis；另一Add用例仍planned且0attempt/0run/0analysis。本验收未重新运行LLM或ATC。

### 本次追加的开放项

| 编号 | 观察及复核依据 | 处理状态 |
|---|---|---|
| WF-QA04 | `validate_design` 对零新增只检查 `existing_evidence` 为truthy；不存在的task字符串、外主题引用乃至非数组都可通过，不能证明本主题已覆盖。 | 已交领域开发；须校验本主题真实引用并保存可追溯快照。引用planned/failed可去重，但报告仍须写未执行/失败，不能要求pass或冒称已验证。 |
| WF-QA05 | `operationView` 检查 `resource_budget`，领域实际错误码为 `resource_budget_exceeded`，预算不足显示错误的继续规划说明。 | 已交宿主开发，对齐真实错误码和管理员调整后复用完整plan的操作。 |
| WF-QA06 | 执行全部按钮对多条ready模型依次await提交202，未等首operation终态；领域拒绝第二条queued/running并发，可能只执行首条且报错。 | 已交宿主开发用两ready模型重放并修正；不得把202当执行完成。 |

WF-QA04来自既有R03“同一泛化任务补齐”与G1证据可追溯要求，不引入跨主题覆盖复用新功能。最终仍需 G2候选冻结、源码/测试复验、真实原生设计提交和浏览器交互补证后判断全部17项标准；当前 **G3未签署**。

WF-QA07（已离线重现并退领域开发）：初始baseline单用例后，把用例修订spec为`Relu [1,3,8,8] shape`，再生成shape设计的用例。结果新增1条/duplicates0，相同spec任务变成2条。根因是编辑版本fingerprint使用整对象digest，而生成去重使用spec/reference/unchanged的canonical digest，不能识别已编辑的同规格版本。开发需统一canonical，并只读重算历史索引、关联实际最新已有版本；不可改写旧fingerprint文件。此为既有精确去重语义，不扩展到语义去重。本次临时内存Store检查未调用真实模型或工具。

WF-QA07返修后独立同脚本复验：新增0/duplicates1，相同spec只有1条，新增case_link准确指向编辑后的版本；原始任务和文件保持。最终关闭仍待候选hash核对。

WF-QA08（独立离线重现、已退开发）：预算不足的源operation为needs_continuation，管理员调足预算后continue completed；对同一源换新的request_id再次continue仍completed并创建不同child，源operation一直needs_continuation，UI会持续显示未完成入口。最小预期是保留原失败和partial，并关联续接child；已续接源不再生成第二个child，相同request_id仍可幂等重放。多段未完从最新child继续，不删除历史。此项与root计划的真实受控预算UI场景直接相关。

WF13实际旧数据独立只读复核：对前轮主题`d6a41271870046dbab76d07107360d03`的真实project.json构造只读服务投影，两次workflow.view一致；返回schema2.0及2份legacy设计，task ID顺序原样保留，原project.json SHA256前后完全一致。未实例化会重启归档运行状态的Service，也未写旧数据或调用模型/工具。

### 2026-11-26 领域最终返修独立复验（待散列冻结）

本人重新运行Python全套：**68 passed in 3.31s**。新增`test_zero_reuse.py`与续接回归不是单纯镜像实现：检查外主题/不存在/非法结构/路径逃逸/符号链接拒绝且旧文件不变；本主题planned/failed复用后报告仍未执行/失败，cases不调用模型生成或工具；精确去重能识别历史整对象fingerprint的编辑版本而不回写旧记录。

源码复核确认零新增的保存入口（worker生成、原生导入、编辑均经_save_design）解析本campaign真实引用并生成用例版本/状态快照散列和文件散列；cases复用时再核真实引用，建立关联；planned/failed的存在不是pass声明。自动模式可按原语义另生成覆盖报告，不能把报告LLM调用误算成模型重生成或ATC重跑。WF-QA04及WF-QA07具备修复复验依据。

WF-QA08同一独立probe复验：原source保留needs_continuation首次失败，新增continued_by准确指向续接child；child.resumed_from准确。对旧source再次使用不同request_id返回同一child，operation总数3（修前4），没有重复下发。锁内原子关联及并发回归覆盖；多段partial从最新child继续。UI需显示已续接历史而非永远可继续，仍待最终浏览器复验。

本节不替代宿主G2、最终manifest或真实原生提交门禁。当前仍未签G3。

## 2026-11-26 最终G2候选独立核对

ROOT冻结`candidate-files.json`共34项运行、模板与测试文件。本人逐项重新计算SHA256，**34项全部匹配、0差异**；独立再次运行全套Python **68 passed in 4.12s**、10组Node全部通过，`git diff --check`无错误。文档入口已复核：README/RUNNING/WORKBENCH采用六阶段；API区分v2与历史兼容，旧limit明确忽略；原生设计角色使用宿主，其余worker来源与后续迁移边界准确。

WF-QA01..04、07..08的领域返修有前后重现与源码/测试依据；宿主候选对真实预算code、续接旧入口、bulk等终态、降级分析文案和可读输入有源码及针对Node检查依据。最终实际浏览器补证尚未全部收到，尤其fresh原生模型提交完整设计/真实终态回执及工作台返回，不能以旧循环会话或schema编译通过代替DS02。

当前G3继续待签，验收未降低17项必需标准。

## 2026-11-27 最终独立验收接替

由 `/root/release_acceptance` 接替因平台额度中断的 `/root/finish_acceptance`。前任尚未签G3，本验收者未修改生产代码，仅维护本验收记录。重新读取AGENTS、SPEC、ARCHITECTURE、PLAN、G1与领域/宿主G2交接后，独立重算候选清单：34项SHA256全部一致，0差异。独立执行Python全套：**68 passed in 7.16s**；10组Node脚本全部通过，`git diff --check`无错误（CRLF规范化提示不是失败）。

本人直接复核了版本/续规划幂等与锁内父子关联、同主题零新增证据快照、生成/编辑精确指纹一致性、严格用例校验与旧数据投影、provider两协议真实增量解码，以及宿主绑定/正文指纹/严格content解析/终态回执/受限工具作用域。测试覆盖不以mock转换成功冒称真实ATC；真实首增量、OM及历史散列沿既有已归属的证据复核。最终界面、fresh原生正常角色链路仍等待ROOT具体补证；此段不构成G3签署。

### WF-QA09：最终编辑界面阻断（2026-11-27）

ROOT真实浏览器操作编辑设计：对预填完整设计JSON仅改objective保存，界面随后切换用例。本人独立只读API确认实际operation为`revise_design/failed`、error=`无效设计patch`，主题`2d2afac7dd184ce4af0625f5f61b4dae`仍只有原设计v1，不能将“提交后切页”当保存成功。原ONNX和OM散列仍为上述f9ee…/9977…，未破坏历史。ROOT已退独立开发`edit_ui_repair`修正编辑DTO/成功处理并同检case；原34候选暂不可签WF06/G3，修后必须更新候选并独立复验。

ROOT提供受控demo预算最终代操作：case_count=1显示needs_continuation，预算未改点击不新建operation；调足100后继续形成3cases、design仍1、calls为空、模型尝试和run均0。source保留首次失败及continued_by，原继续按钮消失显示已续接历史；随后恢复LLM设置。该证据只验证预算/续交UI，不冒称真实LLM或ATC调用。

### Fresh 原生角色链路补证（2026-11-27，待编辑返修后统一冻结）

ROOT在真实DSH3081新建主题`b74ecd4df47046e982900cf575974f53`的全新会话，观察到正常34秒、1轮3步结束，实际调用mgv_get_campaign→mgv_submit_design，提交卡片为completed；点击卡片“回泛化工作台”正确返回该主题设计v1，建议1条、tasks0。没有用此前循环/截断会话替代正常链路。

本人独立只读API核对：import_design operation completed，无error；设计`bb6f54aaf92e4eaea8c3feb5b0d4eade`，source.provider=dsh，session=`session-2affc910-43ab-408d-b866-5928e6fd70c3`、workspace=`ef19979d-68d9-4dfc-a867-d7598a8862f2`与bindings完全一致，recommended_case_count=1、tasks0。ROOT指出原自然语言“输入x为[1,2]”有形状/固定值歧义，拟通过新需求修订明确形状与随机范围，保留未执行v1，不靠覆盖原设计掩盖语义。此为原生模型与领域真实工具回执证据，不宣称所有角色已迁移宿主provider。

### WF-QA10：设计数量与零新增标记冲突（2026-11-27）

ROOT检查fresh原生设计时发现recommended_case_count=1却同时no_additional_cases=true；本人只读核对原设计该字段一致。当前validate_design只在数量0时校验零新增声明，正数分支忽略矛盾标记，因而可把互斥的结构化结论同时落盘。已建议退独立开发做最小一致性校验：可选no_additional_cases须为布尔值，true不能与正数建议用例量并存；不能因此禁止正数设计附已有证据背景。原始已落盘记录保留，不原位“修正”模型输出。此修复与编辑界面返修完成后需重新冻结候选，当前不签G3。

### 六阶段与查看器真实界面补证（2026-11-27）

以下由ROOT在真实DSH3081代操作，本验收者未冒称亲自点击：选中真实Conv→Relu用例，JSON预览可见opset13及输入[1,3,7,9]；本地Netron实际图显示Conv→Relu、权重[2,3,5,5]及输出[1,2,3,4]；DOT有digraph文本和同源图形frame；ATC日志实际第8行begin compile、第28行end binary code generating。结合既有安全查看器代码及本次UI回归，资源链接仍指向真实产物。

ROOT调整到320px后读得正文clientWidth305、scrollWidth305，当前visibleStages仅cases；恢复默认桌面后985=985，仍只有cases主体。截图观察可读、无外层横向溢出，默认视口已恢复。编辑/定向返回与设计一致性仍待小修后的最终候选验证；此补证不提前签G3。

## 2026-11-27 最后返修候选独立复核（38文件）

编辑/定向返回、一致性及原生模板小修均由独立开发交接并停写。ROOT保留原34文件清单为candidate-before-final-fixes.json，更新candidate-files.json为38项。本人重新计算38项实际SHA256，全部匹配，0差异；独立全套Python **72 passed in 5.07s**，12个Node检查脚本全部通过，diff检查无错误。Node数字是脚本组数，不冒称为12条单独断言或端到端用例。

本人源码复核与针对检查确认：编辑DTO只有业务字段，未知/只读字段明确拒绝；实际editForm handler等待operation终态，失败保留内容和错误；来源project/task/stage导航做ID与已加载用例归属校验，同源当前iframe匹配navigation_id后消费目标并清URL，普通重挂载不重放旧回执。Python一致性回归拒绝true+正数及非布尔零新增标志，允许正数设计附背景已有证据；原始错误设计不改写。WF-QA09/10具备源码与回归修复依据，最终关闭仍结合ROOT实际UI验证。

原生模板新资产有固定ID/version、asset+schema散列与实际prompt散列。明确dispatch_request_id只关联accepted、design、对应requirement的真实派发；手工缺引用标为untracked，不会因为同requirement曾派发就伪造模板来源。未知、不匹配、unknown admission与discuss引用均拒绝；本人独立运行test_native_template.mjs及本次全部Node通过。原生实际新修订的template/source/hash匹配仍由ROOT补证后判断。

## 2026-11-27 最终签署接替复核

独立验收由 `/root/signoff` 接替 `/root/release_acceptance`，未参与本轮设计或实现，未修改生产文件。重新读取项目约定、SPEC/ARCHITECTURE/PLAN、G1、G2和既有首次失败/复验记录。本人独立重算最终candidate-files.json的38项SHA256：全部匹配、0差异。重新执行Python全套：**72 passed in 5.07s**；全部12个Node脚本通过（脚本组数，非端到端用例数）；git diff --check通过，仅换行规范化提示。

本次复核包含实际编辑handler/DTO、导航来源与消费、原生模板派发引用测试；不把前任角色的检查冒称本人操作。最终仍等待协调者真实浏览器补证：编辑保存新版本及旧产物不变、跨主题来源返回及普通重开、最新原生设计的实际dispatch/source模板散列一致。收到并核对前，**G3保持未签署**；17项必需标准不变，旧原生异常循环不作为通过依据。

### 最终真实界面与证据复验

协调者ROOT在真实DSH3081/tab4代操作（本人未冒称亲自点击）：设计objective保存产生v2，旧用例标记基于旧设计；编辑Conv用例先提交不完整JSON，弹窗及输入保留并显示解析错误，纠正后保存成功。本人独立GET workflow及读取落盘核对：原失败operation a9b867ae7bce4d4baf7c71d2daffeec3仍保留；新revise_design dd17fd4da0bb4da5a63bbdf9cbe0c558 completed，design 63ae8b2125e34ceaa9f6c467347d01f7/version2。revise_case 357b0b87db4e47a38a1c43b1da443725 completed，新用例ca80ef77098645428c629594c9c30ad9/version2 supersedes原Conv，未生成模型或运行。原Conv和Add仍引用design v1。原模型SHA256=f9ee799a97d8c1e42dbb25721bb5bbd84bee434681b0ebe83c1a85b0f5aa87db；原OM=997733ad19292e9d55caa0579b5af7c18dedb168120ad68dea023fc1dc746dd0，7322字节，与首次实测一致。WF-QA09关闭；WF-QA10按独立程序回归关闭，旧错误设计保留。

ROOT真实跨主题复验：工作台停留A（流式与分步执行验收）→B原生会话展开本轮completed提交卡片→回泛化工作台，标题实际为B（原生设计最终验收）；再选A→B会话→普通“模型泛化验证”入口，标题仍为A，未重放已消费来源。结合本人本轮实际运行来源导航测试，定向返回与普通重开语义通过。

最新澄清需求e2d537f69aca43a3aa5e90275f8fbbd9通过真实nativeDesign派发2297027eea2c4cd2bff66c4a9b1bbd52。ROOT观察真实宿主1分5秒/3steps completed，实际提交design c268101931a14b5e912d582f9f5daf98，tasks0。本人独立读取binding、requirement、design，使用最终候选nativeDesignPrompt及DESIGN_SCHEMA重建：dispatch为accepted/design且需求匹配；source.template_tracking=dispatch_reference，template=mgv.native-design/1.0，SHA256=c6dfaca59dacac47bea136a66b4e10f0b4497fc2b91144a9d906cdca23007ceb，实际prompt SHA256=8bd78fd961ad101fd72ac30036920184231cb549371caa71aba99b236eaf56da，两者均与派发和source准确相同。session-2affc910-43ab-408d-b866-5928e6fd70c3及workspace ef19979d-68d9-4dfc-a867-d7598a8862f2与真实binding相同。设计明确shape[1,2]和随机范围[-1,1]、仅ATC，未执行用例。旧无模板记录未被追补或覆盖。

### 最终逐项结论（G3）

以下通过针对本轮冻结A+B范围，依据本记录前述独立测试/源码复核、实际证据及注明代操作的真实DSH观察；不是无限空间覆盖、所有角色宿主迁移或未实现能力声明。

| 标准 | 结论 | 主要证据 |
|---|---|---|
| WF01 | 通过 | 真实六阶段单正文、桌面与320px无外层溢出；可访问/状态Node检查与既有键盘复核。 |
| WF02 | 通过 | worker真实设计完成先无task；最新native设计tasks0；需求/设计独立落盘。 |
| WF03 | 通过 | 2条真实case关联指定design v1、测试点及结构字段；四类模板和native资产/正文散列可追溯。 |
| WF04 | 通过 | Conv模型单生成runs0；单执行真实OM；Add不动；二次分析仍runs1。 |
| WF05 | 通过 | 自动与分步共享领域动作/状态测试；界面默认自动、可只设计/只用例，实际分步不多执行。 |
| WF06 | 通过 | 最终真实设计v2/派生case v2及supersedes；失败保留输入；旧ONNX/OM散列完整不变。 |
| WF07 | 通过 | AI数量/理由无用户limit；实际受控预算停顿、管理员调足后续接；未静默截断或重复续接。 |
| WF08 | 通过 | 真实provider完成前增量及最终拼接核对；真实native正常工具/宿主流。 |
| WF09 | 通过 | 协议断流/seq恢复/重放与partial禁止执行测试，调用脱敏；无伪造逐字播放。 |
| WF10 | 通过 | 实际历史Conv三次shape错误归类与反馈重放、finish_reason及attempt保存；只修模型错误的回归。 |
| WF11 | 通过 | 固定单算子/级联/分支严校验与独立ONNX检查；真实Conv正确shape首轮生成。 |
| WF12 | 通过 | 真实JSON/Netron/DOT/ATC日志回看、历史产物与关联保留；宿主重启后绑定和详情可继续。 |
| WF13 | 通过 | 旧QA数据两次只读投影一致，ID/路径/原project散列未变，legacy明确。 |
| WF14 | 通过 | 实际ATC事实conversion_passed、仿真/精度not_run；分析malformed降级不抹结果，合法工具失败不改图回归。 |
| DS01 | 通过 | 真实workspace/session绑定重启后保持；跨主题回执与普通入口实际行为正确。 |
| DS02 | 通过 | 最新真实宿主3步完成，真实submit_design终态及领域ID、绑定、dispatch/template/prompt散列相符。旧异常循环不计成功。 |
| DS03 | 通过 | 独立受限工具作用域、外源/错误会话/归档负向测试；真实正确绑定派发，无开放shell。 |

独立验收 `/root/signoff` 于2026-11-27签署本轮 **G3通过**：最终38文件候选、17项必需标准无剩余阻断。首次失败、返修和接替记录全部保留。本结论不宣称新运行了额外ATC、仿真或精度验证，不替代后续环境/能力验收。

已知限制：原生设计试点之外其余角色仍由worker provider执行；模型的测试设计文字仍需工程师审阅，例如本次LLM将2元素张量描述为足够覆盖负/零/正三类，随机一次也不能保证包含零。该说法不构成程序精度或数值覆盖结论，当前仅ATC设计，不以LLM判断代替执行证据。无限模式、自定义算子自动生成、仿真/精度及停止/恢复等仍按PLAN后续范围管理。
