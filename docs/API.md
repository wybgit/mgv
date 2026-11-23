# 本地领域服务API v0.1

当前为可信本机开发API，监听127.0.0.1:8600，无团队鉴权。DSH插件通过此接口工作。
JSON写入使用application/json；跨站Origin写请求拒绝。所有执行接口返回句柄，不阻塞等待LLM/ATC。

| 方法 | 路径 | 行为 |
|---|---|---|
| GET | /api/projects | 读取泛化任务列表 |
| POST | /api/projects | `{title}`创建长期验证主题 |
| GET | /api/projects/{id} | 读取batches、tasks、stage_results、逐工具结果和analysis |
| POST | /api/projects/{id}/generate | `{request, rules:["baseline"], limit:3, plan_only:false, unchanged:false}`追加生成批次 |
| POST | /api/projects/{id}/execute | 执行所有planned task；不重新执行已完成task |
| POST | /api/projects/{id}/reference | multipart字段file上传ONNX；保存原件与哈希，尝试导出DSL，失败明确说明 |
| GET | /api/projects/{id}/files | 列出产物相对路径 |
| GET | /api/projects/{id}/files/{path} | 下载任务范围内文件 |
| GET | /api/rules | 读取内置规则目录 |
| GET/PUT | /api/settings | 读取脱敏配置/更新新批次的默认配置 |

同一campaign有排队或运行中任务时拒绝并发生成批次；不同campaign可以提交，当前单worker按队列执行。
limit是本批上限，不代表随机丢掉用户明确枚举项；规划不足时应在coverage解释。
精确去重指纹由spec及参考模型哈希构成；语义去重尚未保证。
settings的LLM参数为base_url、protocol、model、temperature、timeout、max_tokens、thinking_mode、api_key_env；api_key为兼容诊断入口的只写字段，不回传。
配置快照不包含api_key。首选环境引用与DSH宿主凭据，不建立新的账户系统。

错误JSON为`{error: message}`。当前部分错误仍为文本消息，后续需补齐统一错误码与API版本迁移。
## 真实工作台接口增量设计（待实现，不是现有API声明）
保留generate字段和execute全部planned的既有行为。DSH客户端访问宿主同源代理，由宿主转发固定worker路径；不允许任意URL转发，不能移除Origin校验绕过跨源问题。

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

上述增量已在本轮开发实现，独立验收状态见本轮reviews，不能仅据文档视为通过。DSH下均加同源前缀`/mgv`；宿主使用浏览器认证和Host/Origin栅栏。`GET /mgv/workbench/`是正式客户端iframe页面，历史`/`仍为开发诊断页。

- calls返回记录数组，events为轮询投影`{schema_version,cursor,events,streaming:false}`，不提供伪造token流。
- reports POST返回`{report_id,status:"queued"}`；GET列表/详情含不可变manifest引用及哈希、用例事实coverage、需求批次requirements、缺口与分析。排队尚未落盘可返回404并说明，报告进行中阻止追加。
- deliverables返回`{schema_version,campaign_id,groups:[{id,title,items?,files}]}`，五类id为design/cases/resources/results/analysis。每条file必须实际存在。
- preview返回`{schema_version,file,type,text,lines:[{line,text}],truncated}`，最多1MiB。
- `GET /api/projects/{id}/dot/{path}`返回Graphviz隔离SVG；危险外部资源属性/超时明确报错。
- view-model POST体`{file:"任务内相对ONNX路径"}`，返回`{url,offline:true,version:"9.3.7"}`，url是固定模型token的同源Netron入口。资源只能读取批准包资源和该模型；拒绝远程URL/query、任务外路径及符号链接。代理保留隔离CSP。
