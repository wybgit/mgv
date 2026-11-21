# 开发环境与验证记录

日期2026-11-21。只记录实际完成的检查，未完成项不暗示通过。

## 环境
- Windows仓库：D:\wyb\mgv；WSL Ubuntu20.04 x86_64。
- nvm新增Node24.22.3，npm由10.9.2升级到该Node环境中的12.2.3；未覆盖/usr/bin/node22。
- DSH0.2.2-rc.5安装在nvm24目录，插件依赖固定同版本。
- npm12默认阻止native安装脚本；重新安装时仅允许DSH依赖声明的subprocess-local、koffi、node-pty、google/genai、protobufjs脚本。
- Python使用既有miniconda的3.12.9创建独立venv；默认系统3.8未替换。
- WSL pip默认源下载超时后，使用清华镜像成功安装；确切版本在requirements-linux.lock.txt。

## DSH与API
- 两个用户指定Intern端点真实HTTP200；intern-latest响应模型为Intern-S2。
- DSH Web启动成功；认证入口303，网页200。
- DSH headless通过Intern模型真实调用mgv_list_campaigns，读取Python服务结果成功；未使用模拟模型/工具。
- 凭据位于项目外 ~/.config/mgv/intern.env，权限600；源码不含凭据。

## DSL与分析测试
Windows/WSL均已运行pytest，20项通过。
已覆盖：有效opset13 schema、旧版本算子纳入、新版本算子拒绝、权重精确往返、输入顺序、可选空输入、多输出、tensor属性和If子图属性、错误值数量拒绝、真实输入范围、虚构证据拒绝、分析失败不改变工具结果、精确去重、多批追加、计划不执行、配置快照、编译拒绝不触发重新生成、依赖失败隔离。
未证明所有opset13算子的所有参数组合都能执行或被ATC支持。

## SS928真实转换
- 来源为用户指定官方SVP_NNN_PC_V1.0.6.0包，大小261588349字节。
- SHA256：bc299b05b20b583f50ad8695502f7f1e30b4cdbd4635b0ba63e19849b071b314。
- ATC包版本：6.10.T01.030.B600；运行显示Mapper1.0.0.0_B010 / PICO1.0 / INST2.0.9。
- 本地镜像mgv/ss928-atc:1.0.6.0，ID sha256:39bc100e8b7c1a2cfebc3c5a3ac953e4db79e360e50ac5d2a5b69bb804e3fdde。
- ubuntu20.04镜像拉取未及时完成，因此本次开发镜像复用了已有ai-test-resources_backend:latest（Debian12/Python3.9）作为基础；只复制官方ATC与随包库。未声称厂商Ubuntu18环境验证通过。
- scripts/smoke_atc.py对examples/conv_relu.json真实构建ONNX并在隔离容器中执行ATC，退出0，生成非空OM：7381字节。
- 运行证据：/home/wyb/.local/share/mgv/smoke-atc-20261121/result.json、atc/atc.log、atc/model.om。
- simulation=not_run、accuracy=not_run；未调用任何仿真。

## 真实端到端验收
泛化任务ID：50af26f34cc34cc4bd5f8e8f75bc2fc6；task ID：59d1d4492c96476487d2b2530d89e6fb。
Intern生成计划与JSON DSL、内置构建和ONNX检查、输入数据准备、Docker ATC、Intern末尾日志分析全部完成。首次生成有效，无模型修复。
ATC退出0、OM7381字节；simulation和accuracy均not_run。
LLM分析source=llm、bug_assessment=unlikely，3条证据均经程序核验文件、行号和摘录真实存在。
页面实际检查了任务状态、工具结果、末尾分析、产物链接和在线配置表单。
证据根：/home/wyb/.local/share/mgv/data/projects/50af26f34cc34cc4bd5f8e8f75bc2fc6。

早期开发联调任务64cf43bf6551446f9738c255e93d6cac遇到接口超时，更新worker后保留为interrupted。旧版误将网络超时记为模型无效的问题已修正，未覆盖旧证据。
Intern官方API说明thinking_mode及120秒服务输出限制；结构化生成客户端配置thinking_mode=false、分阶段输出预算，DSH agent工具调用仍保留宿主默认思考策略。
依据：https://internlm.intern-ai.org.cn/doc/docs/Chat/ 。

额外兼容检查：现有原库examples中的conv_example、conv_bn_relu_example、Add_MatMul_example、reshape_example均可由新内置模块构建。

## 待补充验收
独立DSH领域看板、客户知识库、更多数据类型/多输入工具格式、停止/恢复及生产部署不属于本次已实测能力。
