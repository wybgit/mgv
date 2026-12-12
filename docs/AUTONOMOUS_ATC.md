# 自主 ATC 验证

## 运行入口

在 MGV 所在的 Linux 或 WSL 环境准备 Python 依赖、Docker、平台镜像和模型服务。网页与命令行共用 JobManager、平台档案、用例状态和证据格式。任务默认使用 Hi3519DV500。CV610 的平台标识为 Hi3516CV610。

- [新建任务](http://localhost:8600/new) 默认全自动，选择后端、目标 SoC 和审核策略。全局设置可在提交时覆盖。每批讨论最多 1 至 3 轮，按复杂度判断允许简单任务直接形成提案。
- 直接调用 python -m app.verify 可以在没有网页和 API 服务的情况下工作。任务存储在当前 MGV3_DATA 下，默认使用工程 data 目录。运行中的网页服务持有内存任务表，独立进程新建的任务在服务下次启动时加载。
- 网页服务已经启动时，推荐添加 --server http://127.0.0.1:8600。这样任务立即出现在任务中心，并共享服务端并发限制。此时终端退出仅停止观察，停止任务请使用执行总览。
- 自动化调用可以从标准输入传递需求。标准错误输出任务编号，标准输出返回 JSON。results 逐条给出批次、尝试编号、实际 SoC、精度、失败阶段和错误。退出码 0 要求至少有一条用例、任务正常结束、每条 ONNX、GT、转换、仿真与比对通过、完成指定批数且任务分析成功。退出码 1 表示验收未通过，2 表示调用参数或启动错误。verified 只描述技术验证，analysis 单列任务报告状态。

## 命令示例

以下命令在仓库根目录执行。WSL 中若 PATH 首先命中 Windows 版 OpenCode，请先将 MGV_OPENCODE_BIN 指向 Linux 版绝对路径。本机实测使用 /home/wyb/.nvm/versions/node/v22.15.0/bin/opencode。可从 OpenCode、Claude Code 的终端工具或普通 shell 调用。仅用自然语言描述测试目标，无需预先准备参考图。

~~~bash
python -m app.verify --soc Hi3516CV610 --knowledge --discuss '验证分组卷积残差块，输入 1x8x16x16，分别覆盖 group=2 和 group=4，保持输出形状。'
python -m app.verify --backend opencode --soc Hi3519DV500 --discuss '验证 Transformer FFN，输入 1x4x8，经两次投影和中间 Relu，最终与输入相加。'
python -m app.verify --backend claude --soc Hi3516CV610 --discuss '验证双头 MHA 与 FFN 残差级联，输入 1x4x8。'
python -m app.verify --server http://127.0.0.1:8600 --soc Hi3516CV610 --batches 2 --rounds 3 --discuss '每批仅一个用例，第 1 批只测 group=2，第 2 批只测 group=4。Conv → Relu，输入 1x8x12x16，3x3 卷积，保持形状。'
~~~

--continuous 表示手动停止，--batches 指定最大执行批数，两项互斥。--rounds 控制单批审核次数。--no-discuss 取消强制审核，复杂任务依然可以触发审核。每个任务使用一个目标平台。跨平台对照需要相同的模型和输入指纹。

## 后端边界

| 后端 | 配置和职责 |
|---|---|
| configured | 使用设置中的模型端点及凭据 |
| opencode | 使用 Linux OpenCode CLI。可通过 MGV_OPENCODE_BIN 指向可执行文件。默认使用 MGV 模型配置，临时目录隔离会话。服务端设置 MGV_OPENCODE_MODEL 为 provider/model 时使用相应的 OpenCode 用户配置 |
| claude | 使用已登录的 Claude Code CLI 或其服务端凭据，可用 MGV_CLAUDE_BIN 指定路径。使用非交互 JSON 输出，禁用工具、外部 MCP 及命令扩展 |

选择的后端负责知识库匹配、主 Agent 决策、设计、审核、DSL 生成和结果分析。模型仅接收本次调用所需的数据，可能包括用户需求、规格、知识库条目以及日志和证据节选。选择后端前确认其适合处理这些数据。执行工具、镜像选择、改写文件和最终技术判定由本地程序控制。模型异常不会静默切换其他提供方。

## 准入与验证

1. 主 Agent 判断复杂度，按策略请求 A 提案、B 审核并裁决。消息保留泛化批次、讨论轮次和全任务唯一的提案版本。
2. 设计阶段对完整规格进行拓扑检查、分组卷积与 Reshape 约束检查。使用 ONNX 轻量推导图传播中间形状和类型。只实例化小型整型常量，避免在准入阶段构造大权重。
3. 强制检查明确的每批用例数与部分中文编号分批指令。对已验证的结构化规格做去重。当前规则无法覆盖任意自然语言约束，未知维度仍需实际构建和运行。
4. 按 DSL 构建 ONNX，核对实际模型与计划，生成 GT，经 Docker 内的 MindCmd 完成转换、仿真和比对。按尝试保留模型、输入、日志和报告，删除任务时统一处理。
5. 下一批读取已执行模型覆盖与近期失败，经同一套设计审核流程。讨论额度耗尽仍有阻塞时停止并报告，禁止绕过审核。阶段统计只计实际完成该阶段的成功与失败用例。
6. AI 给出解释。确认 ATC 缺陷仍需核查平台支持范围、原模型指纹和独立复验。模型构建失败不构成转换异常。

## 验收

- [CV610 分组残差卷积](http://localhost:8600/jobs/20261212-143402-b5e01f/overview) 由本地独立 CLI 执行。两个分组的实际精度比对均通过。
- [19D OpenCode FFN](http://localhost:8600/jobs/20261212-143931-825862/overview) 使用原生 OpenCode 和工程模型端点。首次规划超时，启用该端点的结构化请求选项后，原需求完成全部阶段。
- [CV610 网页两批复验](http://localhost:8600/jobs/20261212-144631-3e506a/overview) 复用了网页首次提交的需求及设置。首测发现模型提前生成下一批用例，增加批次约束后两批各执行一个用例，分别审核并采纳 v1 和 v2。group=2 与 group=4 的余弦为 0.999981 和 0.999979。
- Claude Code 的命令参数与输出解析有替身测试。当前环境没有可用登录，尚未完成真实 Claude 验收。
- 运行 python -m tests.regression --browser --docker 检查浏览器及本地镜像。跨平台大规模矩阵和线上模型对照另行启用。
