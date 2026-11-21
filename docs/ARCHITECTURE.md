# 架构与边界

采用 DSH 宿主 + 项目内领域核心 + Docker 工具适配器。选择理由：复用 AI 平台的模型/会话/设置能力，同时保证验证流程可以离线、可复现地执行。

## 模块
1. `integrations/dsh`：TypeScript 插件。结构化工具入口和 UI 贡献；只传业务请求/返回结果，不在聊天脚本里拼编译命令。
2. `harness`：Python 领域核心。campaign/batch/task、计划、pipeline、结果/证据存储。
3. `harness/dsl.py`：内置编解码。继承旧 DSL 思路，重新梳理 schema 校验、严格错误和权重保真；不引用原库安装目录。
4. 生成与分析 provider：宿主 DSH 模型服务为主，独立 API 客户端用于诊断/集成测试。角色分别为 Planner、Generator、Reviewer、Analyst。
5. 工具适配器：描述模型输入/产物转换、命令与结果解析；首个适配器为 SVP_NNN ATC-only。
6. Runner：在 WSL Docker 里执行，跟踪容器 ID、镜像 ID、超时和取消。环境档案不改变生成器。

## 阶段契约
每阶段输入为不可变 ArtifactRef + 配置快照，输出 StageResult：stage、status、error_code、started_at、finished_at、artifacts、log_refs、diagnostics。
当前通用执行器位于harness/pipeline.py，Stage声明requires和always。实际任务组装onnx_check、inputs、可选reference和独立tool阶段；生成有界修复在进入执行pipeline前完成，analysis由finally保证所有终态均尝试执行。
阶段声明依赖、可重试性和资源要求。模型修复是生成阶段的有界子流程，转换失败不允许回边到生成器。
不能拿 DSH 的 agent 轮次或 tool-call 次数充当泛化轮数；后台任务句柄只关联领域 task ID。

## 模型和执行环境
默认标准域 opset13，额外 domain 和版本保留在解析数据里；首版生成不能静默启用自定义 domain。
静态 shape 是自动生成策略，不等于解析器可以擅自把符号维度填成1。
ONNX 的合法、参考运行时的可执行、目标工具的支持，分别记录。
环境档案包含 id、image、image_digest/id、tool/version、engine、soc_version、初始化入口、能力、资源限额、输出解析版本。
第一工具能力明确为 convert=true / simulate=false / accuracy=false。

## 运行布局
优先将 DSH Host、Python worker 和 Docker daemon 放在同一 WSL 发行版，模型及产物用 Linux 路径挂载到固定容器路径 `/workspace`。
Windows 浏览器仅是客户端，避免 Windows/WSL/Docker 三种路径到处混用。开发仓库当前为 D:\wyb\mgv；部署代码/大产物建议迁到 WSL 文件系统。
模型/输入只读挂载，产物独立可写。容器不得共享 task 工作目录或使用 mutable latest 作为唯一可追溯身份。

## 独立持久化
DSH 会话是交互日志，业务存储是 task/覆盖的事实来源。一个 campaign 可关联多个会话。覆盖必须从结构化测试点及执行结果计算，不能依赖模型记住全部聊天。
配置变更只作用于新执行，已生成计划保存执行配置快照；执行时凭据通过引用解析，不把明文存进快照。

## 当前实现差距
DSH插件已注册领域工具，主要交互可在DSH对话中完成；领域专用UI尚未实现。
为尽快验证编解码和真实ATC，核心Planner/Generator/Reviewer/Analyst目前通过统一内部API客户端调用模型，尚未全部迁到DSH宿主模型服务。Intern端点已真实验证；DSH模型路由独立配置但使用同一项目外环境凭据。
后续应实现DSH模型provider桥接，令同一配置源驱动各角色，保持领域核心的provider接口，不复制宿主账户系统。
这是明确的分期实现，不应被后续AI误认为要长期维护两套产品模型配置。

## 首版禁止事项
- 不补丁 DSH 内核，不复制其模型配置 UI。
- 不向普通用户开放任意 shell 模板当作“工具插件”。
- 不假装实现仿真、不以 ORT 回环声称 NPU 精度通过。
- 不以统一修复机制吞掉编译器崩溃。
