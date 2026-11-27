# 领域阶段与真实流：开发交接

日期：2026-11-23。开发agent：`/root/generation_audit`（此前仅做只读排查，不承担本轮设计或验收）。G1由`/root/workflow_design`交付并经协调者批准。本文件为G2候选交接，**待独立验收**，不自签G3。

## 实施范围

新增`harness/workflow.py`承载独立需求、设计、结构化用例与异步动作；`workflow_api.py`提供路由；`prompt_registry.py`及`prompts/{design,cases,model,analysis}.json`、`model_examples.json`提供版本模板、真实最小DSL语料和Conv形状反馈；`llm_stream.py`提供OpenAI/Anthropic真实SSE解码与持久seq事件。修改`service.py`接入真实流、拆分model/execute/auto和版本化分析；`web.py`注册接口/旧generate兼容；`workbench.py`报告快照纳入需求/设计和点→用例映射。没有修改DSH/前端所有权文件。

新增/修改测试：`tests/test_workflow.py`（15项专项检查）、`tests/test_service.py`将规划fixture升级设计→用例；`docs/API.md`记录v2动作/事件契约。API先与`/root/dsh_bridge_audit`冻结后实现，native `import_design`的来源需匹配保存binding。

## 动作与版本事实

- requirement仅保存需求；design mode=design不创建task/model；cases由指定设计版本生成，仅显式auto继续执行。默认design未传mode按auto贯通同样阶段。
- model只生成/校验模型，终态model_ready，不调用工具或分析；execute要求已有模型且尚未执行，不隐式生成、不重复运行；analyze只读取证据，新增analysis版本不运行工具。
- 操作用request_id+正文fingerprint幂等；旧head再次编辑冲突。设计和用例修改产生新ID/version/supersedes；旧模型/运行/分析文件不改。运行中编辑可排队派生，旧运行输入冻结。
- 用户limit已从新接口移除，旧generate参数忽略。AI给数量/理由；可依据已有证据零新增。管理员case_count预算触发needs_continuation，保留完整partial，绝不slice。continue携前段/剩余信息，完整段按point/spec去重合并，只有最终完整结构通过验证才提交。
- 精确重复用例不生成新task，新增独立case_links关联既有task与新design point，不改旧task出处；报告按关联列点覆盖。
- 老batch仅在没有v2 requirement_id时作legacy只读投影；新需求尚无设计就真实保持无设计。读取不会改旧ID/路径/hash。

## 模板与失败处理

不直接复制上游首尾标记/动态opset等冲突模板；吸收其分槽/完整格式思路，保存本项目模板ID/version/hash和任务覆盖副本。模型模板含完整有效单算子、级联、分支DSL示例，全部过opset13 full_check。

新用例operators/model_spec优先用于schema选择；legacy才完整词匹配，不再把kernel_size命中Size。修复携previous_ir、原始错误与确定性Conv输出推导字段反馈，不静默改图。重放历史Conv错误[1,2,2,3]能明确应为[1,2,3,4]；测试中一次修复后通过且保留首次失败IR。工具失败不会回炉。

失败记录区分shape_error、intent_mismatch、invalid_dsl、provider/protocol/stream/truncation。length/max_tokens输出不解析提交；断流partial落盘但不执行；provider故障不循环消耗模型修复。当前网络调用仍可非stream fallback，明确streaming=false，不将最终内容切片伪造流。

真实delta写events.jsonl并通过seq重放接口/SSE有限响应提供，前端可按after/Last-Event-ID去重重连。为跨chunk凭据脱敏保留短后缀，delta只来自provider；公开reasoning_summary可见，私有thinking不输出。

## 自测与实际联调界限

最终命令：`/home/wyb/.local/share/mgv/venv/bin/python -m pytest -q /mnt/d/wyb/mgv/tests`，**48 passed**。覆盖：两case独立模型/执行/分析计数、合法ATC拒绝不回炉、重复执行阻止、配置快照、编辑/幂等/head冲突、legacy只读、设计partial继续、预算不截断、native导入无worker调用、零新增、双协议真实格式SSE、断流/截断、跨chunk密钥脱敏、事件游标和跨站拒绝、Conv修复上下文、三个DSL语料严格检查。

本agent未调用真实LLM或ATC。协调者在隔离8601联调发现并退回“v2需求被误投影legacy设计”，已修并加入回归。真实模型调用、DSH原生workspace/会话、浏览器流首增量/重连和ATC需协调者实际观察交独立验收，不以本地协议fixture代替真实通过。

## 已知边界

全角色DSH provider迁移不在本领域实现中冒称完成；worker流标记provider_source=worker，DSH只校验提交设计。SSE为有限replay响应，客户端自动重连，不长期占用单进程worker。续规划以完整JSON段合并；若provider在JSON中途截断，保留partial文本并要求模型重新组织剩余/完整结构，不能把残缺JSON片段当用例。资源预算由管理员配置，需要续规划/调整时显式停住，不自动无限执行。

G2交接后停止改生产候选，验收问题由协调者退回再修。运行中的用户8600及其数据未由本agent重启/迁移。
