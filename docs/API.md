# 本地领域服务 API：流程 v2 与兼容接口

当前为可信本机开发API，监听127.0.0.1:8600，无团队鉴权。DSH插件通过此接口工作。
JSON写入使用application/json；跨站Origin写请求拒绝。所有执行接口返回句柄，不阻塞等待LLM/ATC。

新工作台使用下文“流程动作 API v2”。下表保留历史诊断/脚本兼容入口；不要用旧接口代替逐阶段操作。

| 方法 | 路径 | 行为 |
|---|---|---|
| GET | /api/projects | 读取泛化任务列表 |
| POST | /api/projects | `{title}`创建长期验证主题 |
| GET | /api/projects/{id} | 读取batches、tasks、stage_results、逐工具结果和analysis |
| POST | /api/projects/{id}/generate | `{request, rules:["baseline"], plan_only:false, unchanged:false, request_id?}`兼容映射为v2设计动作；plan_only形成设计与用例，否则自动贯通 |
| POST | /api/projects/{id}/execute | 历史兼容：对所有planned task执行自动模型生成、工具和分析；不重新执行已完成task |
| POST | /api/projects/{id}/reference | multipart字段file上传ONNX；保存原件与哈希，尝试导出DSL，失败明确说明 |
| GET | /api/projects/{id}/files | 列出产物相对路径 |
| GET | /api/projects/{id}/files/{path} | 下载任务范围内文件 |
| GET | /api/rules | 读取内置规则目录 |
| GET/PUT | /api/settings | 读取脱敏配置/更新新批次的默认配置 |

同一campaign有排队或运行中任务时拒绝并发生成批次；不同campaign可以提交，当前单worker按队列执行。
旧客户端可继续发送`limit`，但服务忽略该兼容字段；新接口与界面由AI设计确定用例数量，资源预算不足时显式暂停规划，不静默截断。
精确去重指纹由spec及参考模型哈希构成；语义去重尚未保证。
settings的LLM参数为base_url、protocol、model、temperature、timeout、max_tokens、thinking_mode、api_key_env；api_key为兼容诊断入口的只写字段，不回传。
配置快照不包含api_key。首选环境引用与DSH宿主凭据，不建立新的账户系统。

错误JSON为`{error: message}`。当前部分错误仍为文本消息，后续需补齐统一错误码与API版本迁移。
## 历史工作台接口设计（留档，当前契约见下文）
本节记录早期设计而非当前“待实现”清单；已实现行为由下文“工作台实际接口”和“流程动作 API v2”说明。DSH客户端访问宿主同源受限代理，不允许任意URL转发，Origin校验保留。

| 建议端点 | 契约 |
|---|---|
| GET /api/projects/{id}/calls | 调用记录，含call_id、role、batch/task、status、时间、模型、reasoning_available和输出引用 |
| GET /api/projects/{id}/events?after={cursor} | 可恢复游标的真实状态/输出事件；实现可为SSE或轮询。输出与reasoning摘要分开，API未给时availability=false |
| POST /api/projects/{id}/reports | 固定当时输入集合并触发任务覆盖分析，返回report_id和状态，不覆盖旧版本 |
| GET /api/projects/{id}/reports | 版本列表，标明正式/部分报告及快照时间 |
| GET /api/projects/{id}/reports/{report_id} | manifest、scope、coverage/evidence、gaps、unexecuted、unknown、recommendations及分析状态 |
| GET /api/projects/{id}/preview/{path} | 受限文件预览，类型/大小/截断/行号明示；原下载接口不变 |
| POST /api/projects/{id}/view-model | 请求本地Netron查看，参数仅允许任务内ONNX引用，不接任意系统路径或外部URL |

五类交付索引从已有计划、task、artifact、tool result、analysis和新report投影，返回类型、标题、来源ID、版本、文件引用。不得把报告完成当成验证通过。
开发可根据宿主能力细化端点，但须同步本文和验收记录。reasoning内容只限服务端API实际返回摘要，所有调用数据先脱敏；不提供获取模型内部隐藏推理的接口。
生产部署前必须增加访问控制、凭据提供方隔离、任务配额和上传/产物生命周期管理；当前不承诺生产多用户服务。

## 2026-11-22 工作台实际接口

上述增量已在2026-11-22实现并留有独立验收，新的六阶段升级验收见reviews/2026-11-23-workflow-redesign，不能仅据文档视为通过。DSH下均加同源前缀`/mgv`；宿主使用浏览器认证和Host/Origin栅栏。`GET /mgv/workbench/`是正式客户端iframe页面，历史`/`仍为开发诊断页。

- calls返回记录数组，events为轮询投影`{schema_version,cursor,events,streaming:false}`，不提供伪造token流。
- reports POST返回`{report_id,status:"queued"}`；GET列表/详情含不可变manifest引用及哈希、用例事实coverage、需求批次requirements、缺口与分析。排队尚未落盘可返回404并说明，报告进行中阻止追加。
- deliverables返回`{schema_version,campaign_id,groups:[{id,title,items?,files}]}`，五类id为design/cases/resources/results/analysis。每条file必须实际存在。
- preview返回`{schema_version,file,type,text,lines:[{line,text}],truncated}`，最多1MiB。
- `GET /api/projects/{id}/dot/{path}`返回Graphviz隔离SVG；危险外部资源属性/超时明确报错。
- view-model POST体`{file:"任务内相对ONNX路径"}`，返回`{url,offline:true,version:"9.3.7"}`，url是固定模型token的同源Netron入口。资源只能读取批准包资源和该模型；拒绝远程URL/query、任务外路径及符号链接。代理保留隔离CSP。

## 流程动作 API v2（2026-11-23）

旧project/task ID及artifact路径保持；新阶段使用以下同源接口。每次动作携唯一`request_id`，相同ID相同正文返回原operation，不重复下发；相同ID不同正文拒绝。所有动作异步返回202，读取operation状态而非把HTTP202当成功。

| 方法/路径（前缀`/api/projects/<pid>`） | 输入/输出 |
|---|---|
| GET `/workflow` | `{schema_version:"2.0",requirements:[],designs:[],tasks:[],operations:[],bindings:{},budget:{}}`；旧batch投影legacy，不回写伪造设计 |
| POST `/workflow/actions` | `{action,request_id,...}` → `{id,operation_id,status:"queued",action,...}` |
| GET `/operations/<operation_id>` | `{status:queued/running/completed/failed/needs_continuation/interrupted,result?,error?,error_code?,partial_output?,continuation?}` |
| POST `/bindings` | 宿主校验workspace/session后保存`{workspace_id,session_id}`；普通iframe不能获得任意绑定能力 |
| GET `/stream?after=0` | `{events:[{seq,type,call_id,role,task_id,at,delta?,status?}],cursor,streaming:true}`；只取seq>after |

`Accept:text/event-stream`时`/stream`返回同样事件的SSE：`id:seq / event:type / data:JSON`，无事件返回heartbeat。有限批次响应后客户端重连，使用`Last-Event-ID`或after，不重复拼接。`output_delta`来自实际provider，`call_started/call_finished`是生命周期事实，非token。非stream provider响应明确记录streaming=false。

动作字段：

- `requirement`：`request,rules?,template_overrides?`，只保存需求，result.requirement_id。
- `design`：已有`requirement_id`或`request,rules`；`mode=design|cases|auto`（缺省auto）。design仅独立设计，cases设计后生成用例，auto贯通模型/工具/分析；数量由模型解释，无用户limit。
- `cases`：`design_id,mode?`，只有显式auto继续执行；result.task_ids/duplicates。test_points映射完整方提交。
- `model / execute / analyze`：`task_id,base_version?`；model只产模型（内部model-only模式），execute要求已产模型且未执行，analyze只分析已有证据；不会隐式生成或重跑ATC。这里的单用例execute与上表旧`POST /execute`自动处理全部planned的兼容行为不同；新工作台批量按钮逐个调用v2 execute，仅处理已有模型的待运行用例。
- `revise_design`：`design_id,base_version,patch`；`revise_case`：`task_id,base_version,patch`。新ID和版本并记录supersedes，旧产物不改写。
- `continue`：`operation_id,request_id`；仅可继续needs_continuation操作，恢复实际未完成阶段（包括自动流程内的cases），固定原design_id并携前段完整结构/截断文本及剩余说明，完整合并校验后才提交，不重新生成已完成设计、不运行截断JSON。`response_truncated`后的后续响应仍会合并此前结构化段，原始partial文本仅作修复上下文。
- `import_design`：`requirement_id,content,source:{workspace_id,session_id,request_id?}`；来源必须匹配bindings，纯校验/落盘，不再次调用worker LLM。result.design_id/version。

设计content必需：`objective`、`scope/constraints/coverage_dimensions/exclusions/open_questions`字符串数组、`test_points:[{point_id,intent,variation,rationale,expected_evidence:[]}]`、`recommended_case_count`非负整数、`count_rationale`、`complete:true`。零新增还需`no_additional_cases:true,existing_evidence:[]`明确已有证据；不得强造重复用例。

零新增的`existing_evidence`必须为非空字符串数组，格式为`task:<本主题用例ID>`（或该ID本身）及`tasks/<本主题用例ID>/<实际文件>`。新设计保存前校验引用存在且属于本campaign，拒绝外主题ID、路径逃逸及符号链接；保存`evidence_refs`中的用例版本/状态快照散列和文件散列。旧历史设计只读，不追写伪造证据。零新增的cases动作不再调用用例生成provider，建立到已有用例的`case_links`，不生成模型或运行工具。报告按已有用例真实状态列为未执行、失败、未知或已有证据；“复用”不等于验证通过。

用例content为`{cases:[{title,intent,spec,rule,point_ids,operators,preconditions,model_spec:{opset:13,nodes,inputs,outputs},input_strategy,expected_checks,bug_signals,limitations}],complete:true}`。数量改变需count_rationale；point_ids必须属于指定设计且覆盖所有测试点。模板资产位于`harness/prompts/`，调用保存template_id/version/hash；单任务覆盖保存在需求修订，不能改变安全/DSL执行契约。

设计与用例生成均使用需求批次冻结的mode、provider及工具配置；全局设置变化只影响新需求批次。凭据运行时解析，不写入快照。用例编辑重用与生成相同的单用例结构校验，包括opset13、设计点引用、算子/节点一致性和静态输入输出声明；无效编辑不派生新版本，也不改原产物。

精确用例身份在生成和编辑路径统一为`spec.strip()`、该批参考模型SHA256及`unchanged`用途的散列，不承诺自然语言语义去重。查询已有历史修订时只读重算同一身份，不修改其原散列或文件；同身份有多修订时关联最新记录。重复生成只新增`case_links`指向已有用例及新设计点，不覆盖已有模型/运行/分析，也不重复执行已存在用例。

管理员`resource_budget.case_count`为当前调度资源限制，区别于模型建议用例数。完整用例超过预算时operation为`needs_continuation`、`error_code=resource_budget_exceeded`，全部用例保存且不提交task。预算未调足的continue直接报错，不增加operation或再调用模型；管理员通过settings调整预算后continue校验并提交已保存完整用例，保留原设计和全部测试点，不静默分割/丢弃。原needs_continuation记录不覆盖，新操作引用其source_operation_id。

每个未完成操作最多建立一个直接续操作：源记录保持原status/partial，并原子保存`continued_by`；子记录保存`resumed_from`。重复点击同源（即使新request_id）返回已有子operation，不增加模型调用、用例或报告。子操作再次未完成时只能继续该最新子操作；界面不再给已续接源显示活跃继续按钮。同request_id若与其他操作冲突仍拒绝，重连重放不受后来资源预算变化影响。
