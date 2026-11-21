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
生产部署前必须增加访问控制、凭据提供方隔离、任务配额和上传/产物生命周期管理；当前不承诺生产多用户服务。
