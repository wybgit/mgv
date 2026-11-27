# 业务流程重设计：协调记录

日期：2026-11-23。基线提交1f7107118d36cd315ed66bfaa111e17c3f15457d。

用户要求从平铺页转为需求→测试设计→测试用例→模型/验证→分析的专业流程，支持逐节点查看修改、独立操作和用例详情；结构化模板、真实流式输出；评估工作台管理下发+DSH原生对话的职责分工；移除用户指定批次数量上限，AI依据需求确定；排查上游prompt模板使用情况和模型生成成功率问题。

角色：协调/root；独立设计/root/workflow_design；只读生成链路调查/root/generation_audit；只读DSH SDK调查/root/dsh_bridge_audit。调查者不视为实现/验收角色。当前仅G1调查设计，没有开发或G3签署。原工作区已推送且干净，禁止将前轮G3当本轮验收。

已确认实现差距：Planner直接出tasks，独立设计对象未实现；start仅选择所有planned；execute同时包含生成、验证和finally分析；调用provider没有stream，events只是快照；IR_GUIDE是精简内嵌示例，尚需比对上游模板。最新需求覆盖旧界面约定，但保留历史证据、合法模型失败不可改图、工具独立结果及SS928 ATC-only边界。

已向用户可选澄清：原生关联对话或工作台为主；默认自动贯通或分阶段触发。关键选择未确定前不实施依赖该选择的界面/会话重构。可独立推进源码调查、失败分类与接口设计。

## G1 交接及用户确认

用户已明确选择“工作台＋关联对话”和“保留默认自动贯通，可选择分步”。独立设计/root/workflow_design已完成并停写design.md，协调确认G1通过，A+B均为本轮范围，WF01..14及DS01..03不得凭实现方便降级。

开发所有权：/root/generation_audit在只读调查完成后承担领域开发（Python模块、模板、协议、Python测试、docs/API.md）；/root/dsh_bridge_audit承担宿主/前端开发（integrations/dsh、workbench静态资源、Node测试）。两者均非设计或验收角色。独立验收/root/workflow_acceptance先预检，G2后检查候选。协调者只做交接和真实浏览器代操作，不自签。

初步API沟通：workflow投影、workflow/actions、operations/:id、bindings、stream?after=N，以领域开发正式契约为准。旧数据路径/ID/hash必须保留，不为界面重设计重写历史。

## 保留零新增语义

协调复核原R03：再次补充相同或已覆盖需求，AI可明确判定无需新增用例，给数量0、理由和已有覆盖引用；完整零新增不能被误报规划失败，也不生成模型/重跑ATC。已交两开发及独立验收，属于保留原需求，不改变G1范围。原设计agent已停止，补充调用受平台线程限制，故由协调记录既有需求的解释，不冒称设计agent重新签署。

## 开发联调观察（不是G3）

独立QA：worker8601，数据/home/wyb/.local/share/mgv/workflow-qa-20261123；DSH3081，DSH_HOME=/home/wyb/.local/share/mgv/dsh-workflow-qa。既有3080/8600未重启。新建主题99d524421b704e309c88b6f5b24463a4，需求保存operation a2634600ddd64708874b29285f5cad55，暂未调用LLM/ATC。

发现并退开发：v2 requirement-only被workflow投影为legacy设计（误导）；宿主defineTool要求DSH参数DSL，标准JSON schema的additionalProperties/required嵌套编译失败，开发已加真实注册测试；之后真实关联对话遇到preset工具作用域未知（只知working_directory），仍开放。不能把语法检查或模块导入通过当作原生会话试点已完成。

浏览器由协调者在真实3081代操作；认证通过本机临时跳转读取项目外运行log，不输出或入仓token。最终结果尚未观察，不签G3。

## 2026-11-24 继续开发与独立验收

原领域开发/root/generation_audit、原宿主开发/root/dsh_bridge_audit和原验收/root/workflow_acceptance因平台使用额度中断，不能据此冒称已完成。新独立宿主开发/root/workflow_host_repair、领域返修/root/workflow_domain_repair、独立验收/root/workflow_review_final接替；后者保留原验收记录，不修改实现。

真实分步补证：主题2d2afac7dd184ce4af0625f5f61b4dae由设计生成2case后，ROOT在真实3081对Conv→Relu b4c5dfc5452f4376b7bf9767dae5229d点击单模型生成，首轮有效；输出[1,2,3,4]，另Add仍planned/0attempt。单独执行后ATC转换通过，OM7322字节，runs1/analyses0。单独分析第1次输出malformed JSON保留降级版；重新分析第2次source=llm，analyses2而runs仍1，未重跑模型或ATC。首次分析降级UI误称LLM判断已退宿主修正，需最终复验。

原生工具作用域根因已用实际DSH作用域链复现：preset工具对后代agent被allow[]隐藏。新宿主开发在agent/created注册领域工具并保留全局隐藏/执行guard；真实重启3081后同session第2轮出现工具新增6个，读取任务、文件与主题为真实工具调用和回执，不再模拟文本。结构化设计提交仍在观察，未签DS02。

独立验收在48项原Python通过后额外发现：auto用例续规划错阶段、编辑用例未完整校验、模式快照被当前设置覆盖，均退领域返修，不将测试通过当完整正确。新版57项领域自测待独立复验。needs_continuation前端遗漏也已退宿主修复。最终G3仍未签署。

## 2026-11-27 最终收尾与交接

独立开发完成后停止生产文件修改，最终候选38项散列固定。平台额度/会话中断导致验收由/root/release_acceptance移交/root/signoff；后者独立复核实际源码、72项Python测试及12组Node脚本，不倒签前任浏览器操作。

ROOT在真实DSH3081复验：2d主题设计objective编辑生成v2；Conv用例编辑先用非法JSON，错误保留输入与弹窗，纠正后生成ca80ef77098645428c629594c9c30ad9 v2；旧用例显示已派生/旧设计提示。独立验收另查原模型与7322字节OM散列未变。历史无效patch操作保留，不能误当本次保存失败。

最新原生派发2297027eea2c4cd2bff66c4a9b1bbd52以澄清需求e2d537f69aca43a3aa5e90275f8fbbd9提交设计c268101931a14b5e912d582f9f5daf98，真实工具回执completed，用时1分5秒；仍0用例、0执行。旧错误设计保留，新设计分离shape与样本值。模板、schema、实际prompt散列及绑定由独立验收核对。LLM文字仍不能证明数值覆盖或编译后精度。

浏览器跨主题复验：当前A=流式与分步执行验收，切到B原生会话并点击提交设计回执的“回泛化工作台”，正确到B=原生设计最终验收；改选A后，离开并普通重开插件仍为A，不重放旧回执。

恢复正常3080/8600入口，保留原workbench-qa-20261122数据目录，实际插件加载六阶段、3个历史主题。后台由Windows隐藏Start-Process持有WSL进程，避免终端会话清理使服务退出；认证采用DSH打印URL的正常登录交换，token未入仓。QA3081/8601为独立验收数据，不覆盖用户历史。最终G3结论以acceptance.md独立签署为准。
