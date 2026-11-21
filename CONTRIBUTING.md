# 开发与 AI 接手指南

修改前按顺序阅读 [AGENTS.md](AGENTS.md)、[产品规格](docs/SPEC.md)、[架构](docs/ARCHITECTURE.md) 和 [开发计划](docs/PLAN.md)。不要从诊断 UI 反推产品目标；DSH 是主要入口，已确认需求是事实来源。

## 本项目怎样开发

每轮使用三个不同的 agent：**独立设计 → 开发 → 独立验收**。设计先冻结范围与编号验收标准，开发按任务单实施并自测，验收 agent 直接检查文件和行为。

角色边界、G1/G2/G3 门禁、阻断缺陷退回及复验方式以 [独立 agent 流程](docs/DEVELOPMENT_WORKFLOW.md) 为准。开发者不能签署自己的验收通过；历史初版测试不能倒签为此流程下的新验收。

工作项记录放在 `docs/reviews/<日期>-<主题>/`，使用 [设计模板](docs/templates/change-design.md)、[开发模板](docs/templates/change-development.md)、[验收模板](docs/templates/change-acceptance.md)。开发记录逐条说明验收标准对应的改动、真实自测、限制，并明确写“待独立验收”。

## 找到正确的扩展位置

| 修改目标 | 主要位置 | 要守住的边界 |
|---|---|---|
| 泛化规则 | `harness/rules.json` | 明确适用条件、风险、来源与判定，不向所有请求无差别注入全文 |
| DSL 兼容 | `harness/dsl.py` | 使用 ONNX schema/Proto，不做静默降级或随机替换 |
| pipeline 阶段 | `harness/pipeline.py`，由 service 组装 | 明确依赖、产物和错误，不增加隐式回炉 |
| 验证工具 | 独立适配模块，经 `plugins.run_tool` 分派 | 工具独立结果，配置有校验，不能污染模型生成器 |
| LLM provider | 当前统一客户端 `service.llm` | 后续桥接 DSH 宿主配置，保持领域 provider 边界 |
| 日志分析 | `harness/analysis.py` | 不改变工具结果，证据字段需校验 |
| DSH 集成 | `integrations/dsh` | 不修改已安装宿主源码，固定版本后实测注册 |
| 诊断呈现 | `harness/static/ui.mjs` 与 `app.js` | 状态映射与领域值分离；未知状态和工具保留可读兜底 |

接口变化先更新契约和兼容要求，再实现。只有用户确认的行为变化写入 SPEC；架构取舍写入 DECISIONS；未完成能力保留在 PLAN。

## 怎样自测和交接

根据改动风险选择有意义的测试，普通测试不得依赖 API 密钥、Docker 或 NPU 工具包。

```bash
cd /mnt/d/wyb/mgv
$HOME/.local/share/mgv/venv/bin/python -m pytest -q
node tests/test_ui_helpers.mjs
git diff --check
```

界面变更还应记录实际页面操作、状态解释、错误反馈和自动刷新行为；只读源码不能写成浏览器实测。真实 ATC / LLM 检查需显式执行并保留环境与证据，不用模拟成功替代真实工具验收。

交接时说明改动文件、逐条自测结果、未验证项和后续限制，等待独立验收 agent 的结论。阻断项修复后保留首次失败记录并复验，不降低标准迁就实现。

## 环境与资料

运行、凭据、CLI 与安装说明见 [运行指南](docs/RUNNING.md)；所有文档入口见 [文档导航](docs/README.md)。

本机 WSL 环境和运行数据位于仓库外，不得把现场绝对路径作为核心模块依赖。当前新建 Git 仓库尚无提交；初版已暂存以供整体审查，未推送远端。
