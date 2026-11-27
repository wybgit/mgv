# 架构与边界

采用 DSH 宿主 + 项目内领域核心 + Docker 工具适配器。选择理由：复用 AI 平台的模型/会话/设置能力，同时保证验证流程可以离线、可复现地执行。

## 模块
1. `integrations/dsh`：JavaScript ESM 插件及固定版本客户端bundle。结构化工具入口、导航slot和同源受限代理；只传业务请求/返回结果，不在聊天脚本里拼编译命令。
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
DSH插件已注册领域工具；2026-11-22已实现正式客户端导航/main slot，挂载同源工作台，调用固定worker代理。工作台、不可变覆盖报告和离线查看器的本轮独立验收见reviews/2026-11-22-workbench；不以实现代替验收。覆盖矩阵与暂停/恢复未实现。
为尽快验证编解码和真实ATC，核心Planner/Generator/Reviewer/Analyst目前通过统一内部API客户端调用模型，尚未全部迁到DSH宿主模型服务。Intern端点已真实验证；DSH模型路由独立配置但使用同一项目外环境凭据。
后续应实现DSH模型provider桥接，令同一配置源驱动各角色，保持领域核心的provider接口，不复制宿主账户系统。
这是明确的分期实现，不应被后续AI误认为要长期维护两套产品模型配置。

## 2026-11-23流程升级设计（开发与验收中）

用户已确认工作台管理＋关联DSH原生对话，默认自动贯通并支持分步。领域对象按需求修订→设计版本→用例版本→模型版本→工具运行→分析版本→报告快照关联；界面采用六阶段导航。修改派生版本，已运行的输入和产物不覆盖。

领域阶段通过显式命令与operation ID调度；自动贯通复用同一组命令。provider流先记录带序号的真实增量，再经受限同源接口呈现；完整输出校验通过才提交设计、用例或DSL。提示词资产保存模板ID、版本和散列，生成失败按响应/DSL/形状/意图/网络分类。

宿主桥负责真实workspace/session绑定、原生导航和显式下发，不透传任意会话控制。原生设计角色通过领域工具提交结构化产物，worker负责校验与持久化；其他角色仍走领域provider时明确标注来源。仅把iframe内容或已完成文本放进聊天，不视为完成宿主模型接入。具体SDK事实、验收标准和当前限制见reviews/2026-11-23-workflow-redesign；本节是目标架构，完成情况以G3为准。

## 首版禁止事项
本节之前的“当前实现差距”是历史状态；2026-11-22新增真实工作台建设，是否完成以工作项独立验收为准。
- 不补丁 DSH 内核，不复制其模型配置 UI。
- 不向普通用户开放任意 shell 模板当作“工具插件”。
- 不假装实现仿真、不以 ORT 回环声称 NPU 精度通过。
- 不以统一修复机制吞掉编译器崩溃。

## 2026-11-22真实工作台增量（已实现，独立验收另记）
DSH正式客户端通过dsh.client/./client构建挂载，使用宿主同源受限代理调用worker，保留Origin校验；不能为了浏览器方便把worker暴露为任意跨域服务。代理校验固定路径/方法、任务身份、大小与取消，不透传凭据。
新增LLM调用记录与事件服务：call_id、campaign/batch/task、role、status、时间、模型身份、API输出及可用reasoning摘要、错误、脱敏产物引用。由真实API流或完成事件驱动，客户端不得用计时器伪造输出流。
新增任务报告服务：先固定输入快照及manifest，再由LLM解释覆盖；报告有report_id/version、input_manifest/hash、需求/批次/用例集合、逐需求覆盖证据、缺口、未执行/失败/未知、建议。运行中可生成显式“部分报告”；完成后生成正式快照。任何报告均不可宣称无限组合空间绝对完备。
新增只读artifact呈现层：受限路径与媒体类型、限长文本、日志行号、隔离DOT渲染、本地Netron会话。原始文件始终可追溯，预览失败可下载；不执行artifact脚本或外部资源。
五类交付视图由同一领域数据投影，不能复制出第二份task/结果真相源：测试设计、测试用例、测试资源、测试结果、测试分析报告。
