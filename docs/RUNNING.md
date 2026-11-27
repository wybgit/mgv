# 运行与使用指南

本指南面向首次使用者和本机开发者。项目的主要入口是 DSH 插件，领域服务同时提供开发诊断页。

## 本机启动

当前仓库 `D:\wyb\mgv`，WSL 路径 `/mnt/d/wyb/mgv`。在两个 WSL 终端分别运行：

```bash
bash /mnt/d/wyb/mgv/scripts/start-worker.sh
bash /mnt/d/wyb/mgv/scripts/start-dsh.sh
```

第一条启动本地领域服务，第二条启动 DSH。打开 DSH 打印的登录 URL，在模型设置中选择 Intern 提供方的 `intern-latest`。URL 含登录 token，不要分享或写入项目文档。

首次使用另一浏览器、清除 Cookie 或登录失效后，直接打开普通地址可能显示 `dsh web authentication required; reopen the URL printed by dsh web.`。请重新打开当前 DSH 启动终端打印的完整登录链接，认证后会自动跳回普通地址。登录和使用保持相同主机名及端口，`localhost`与`127.0.0.1`不能混用。工作台应从已认证的DSH侧栏进入，不单独复制iframe地址作为登录入口；不要禁用宿主认证来绕过提示。

在侧栏点击“模型泛化验证”打开真实插件工作台。新建主题后，按六阶段导航保存需求、生成测试设计和用例，再生成模型、执行与分析；同一主题可继续追加。具体操作见 [工作台指南](WORKBENCH.md)。选择“在DSH对话中设计”时使用宿主模型与领域工具提交设计；普通自动链路及其余角色仍使用领域provider，界面标明来源，尚未完成全角色迁移。

开发诊断页为 [http://127.0.0.1:8600](http://127.0.0.1:8600)，可查看泛化任务、上传参考模型、审阅计划、配置执行环境和下载产物。当前服务仅用于可信本机开发，不提供团队鉴权。

## 一次验证怎样完成

1. 在 DSH 新建或查找一个泛化任务，明确验证主题。
2. 描述测试需求，选择基础结构、静态形状边界或级联规则。
3. 由需求生成独立测试设计，再由设计生成用例。默认自动贯通；需要审阅时选择“仅生成测试设计”或“生成设计与用例”，不要求填写用例数量上限。
4. 每个用例生成一个模型，并完成一次工具验证；也可分别点击只生成模型、执行本用例、分析本次结果。模型自身错误才允许有限修复，重新分析不重跑ATC。
5. 分别查看执行状态、各工具结果和末尾日志分析。当前 SS928 只判断 ATC 转换，精度显示“未执行”。
6. 在同一泛化任务继续补充需求，保留已执行 task 和证据，追加新的测试点。

DSH兼容工具包括主题创建/查询、生成、执行与产物读取；新增 `mgv_submit_design`、`mgv_workflow_action` 和 `mgv_get_operation` 支持原生设计提交及分步动作。受限泛化对话只开放其所需的领域工具，不安装shell执行器。提交返回operation或批次句柄不表示验证完成，需要读取最终状态。

## 状态怎样理解

| 页面信息 | 含义 |
|---|---|
| 待执行计划 | 只生成了计划，尚未开始模型生成和工具验证 |
| 执行已完成 | 流程已经收尾，不等于所有工具验证通过 |
| 模型转换通过 | 对应工具返回成功并产生符合检查要求的模型产物 |
| 尚未配置 / 适配器暂不支持 | 当前环境或适配范围尚不满足，不能直接归类为编译器 bug |
| 精度未执行 | 当前链路没有做精度判定，不能视为精度通过 |
| 疑似软件缺陷 | LLM 基于日志提出判断，仍需复现及根因确认 |
| 证据不足 | 当前材料不足以判断，不能强行确认缺陷 |

## 数据和模型配置

本机运行数据默认保存在 `/home/wyb/.local/share/mgv/data`，与仓库和 DSH 聊天日志分开。模型、输入、工具日志与分析证据按泛化任务和 task 归档。

本机凭据通过项目外 `$HOME/.config/mgv/intern.env` 提供 `INTERN_API_KEY`；文件权限为 600。凭据不应进入源码、配置快照或报告。

当前 API 客户端支持：

| 协议 | Base URL |
|---|---|
| `openai-completions` | `https://chat.intern-ai.org.cn/api/v1` |
| `anthropic-messages` | `https://chat.intern-ai.org.cn/v1` |

客户端会追加协议路径，不要重复填写完整的 `/chat/completions` 或 `/messages` 路径。DSH 的模型设置与领域服务的诊断配置目前仍有分期实现差距，详见 [架构说明](ARCHITECTURE.md)。

诊断页可修改端点、模型和工具环境；协议字段目前通过 [settings API](API.md) 配置。保存配置只影响新批次，已有计划保留原快照。工具 JSON 是高级配置，供可信管理员使用；适配约定见 [PLUGINS](PLUGINS.md)。

## 命令行与自测

模型编解码内置在项目中，不依赖原 `irjson_model` 安装目录或 CLI。

```bash
cd /mnt/d/wyb/mgv
PY=$HOME/.local/share/mgv/venv/bin/python
"$PY" -m harness.cli json-to-onnx --input examples/conv_relu.json --output /tmp/conv_relu.onnx
"$PY" -m harness.cli onnx-to-json --input /tmp/conv_relu.onnx --output /tmp/conv_relu.json
"$PY" -m harness.cli catalog --operators Conv Relu
"$PY" -m pytest -q
```

真实 ATC 检查必须显式运行 `scripts/smoke_atc.py`，使用新的输出目录，不覆盖历史证据。普通测试不需要真实 API 密钥或 NPU 工具包。

## 换一台开发机

- Python >=3.10，创建独立虚拟环境；Linux 安装 `requirements-linux.lock.txt`，Windows 诊断开发可安装 `requirements-dev.txt`。
- Docker 在 Linux x86_64 / WSL 环境执行；按 [工具适配指南](PLUGINS.md) 准备 ATC 镜像。
- Node >=24.9，DSH 固定 `@deepseek-ai/dsh@0.2.2-rc.5`；本机使用 nvm 的 Node 24 和独立 Python 3.12 虚拟环境。
- 在 `integrations/dsh` 运行 `npm ci --ignore-scripts`，调整 `dev.patch.yml` 和启动脚本里的仓库位置。
- npm 12 的宿主原生依赖安装处理见 [验证记录](VALIDATION.md)；本插件自身没有原生依赖。
- 在项目外配置凭据，固定 DSH 与插件依赖版本后重新验证。

## 连接与结果排查

- 页面无法连接：检查 worker 终端是否启动、是否出现端口占用，确认访问 `127.0.0.1:8600`。
- DSH 找不到工具：检查插件 overlay 路径、宿主版本和 worker 服务；不要修改宿主源码来绕过注册问题。
- 任务显示已中断：表示上次运行未正常收尾；原证据仍保留，不会自动伪装成成功或静默重跑。
- 工具未配置或镜像不可用：检查对应环境档案；不要把环境问题解释为编译器缺陷。
- ATC 失败：查看该工具的退出码和日志，再看有证据引用的末尾分析；不要通过修改合法模型抹除失败。

当前 DSH 六阶段工作台已实现；原生对话先承载测试设计，其余生成与分析由领域 worker 执行。仿真/精度、自定义算子执行和无限模式尚未完成。进度以 [开发计划](PLAN.md) 为准。
