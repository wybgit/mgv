# mgv — ATC 泛化验证工具

自然语言 → AI 拆解测试用例 → IR JSON → ONNX → golden 推理 → 容器内 ATC 编译+指令仿真 → 精度比对（余弦≥0.95）→ AI 归因报告。失败自动回炉。

## 启动

```bash
pip install -e .            # fastapi uvicorn httpx aiosqlite numpy onnx onnxruntime
python run.py               # http://127.0.0.1:8600
```

前置条件：

- `data/.env` 含 `INTERN_API_KEY=...`（LLM：intern-latest）
- docker 镜像 `mgv/qiankunbp-svp:5.0.3.17` 可用（mindcmd oneclick）
- `web/dist/` 已构建（`cd web && npm i && npm run build`）；部署后完全离线

在设置页的「Docker 模型验证后端」中填写新镜像引用。可先检查 Docker 与本机镜像是否可用，再保存。替换镜像需要提供兼容的 MindCmd oneclick 环境。新任务保存提交时的镜像引用，后续更改全局设置无需重启，并且不会改变这些任务的镜像引用。ATC 产物报告包含实际使用的镜像 ID。

## 页面

- `/` 任务中心（列表、搜索、删除、下载）。
- `/new` 从固定模型或参数泛化模板开始，也可直接输入描述，并勾选可复用的测试场景。内置场景包括边界值和常用参数，可添加包含多条 Prompt 的场景。Conv 泛化支持多轮确认和平台预检。ONNX 种子入口支持预览、原样验证及结构参考变异。
- `/jobs/:id` 查看用例列表，分析覆盖缺口，或在「添加子任务」直接输入新增用例描述，由原始需求、已选场景与已有用例共同生成候选。勾选确认后，候选用例会加入现有任务并执行。任务使用已选场景的提交时配置。场景用例的名称带有场景前缀，在该任务内唯一。
- `/jobs/:id/overview` 查看执行状态、阶段结果和精度，可手动运行或重新运行 AI 归因。归因依据已执行阶段和精度证据，给出可能原因与复查建议。
- `/jobs/:id/cases/:cid` 查看流水线、产物、IR 图和日志。LLM 日志可切换输出内容与模型返回的思考内容。编辑用例 Prompt 后可从头执行，旧轮次仍可查看。可对保留模型和输入的尝试下载复现包或原样复现。
- `/settings` 配置 LLM、验证开关、平台镜像档案、默认精度规则和并发池，并运行双平台能力矩阵。

## 回归测试

在仓库根目录执行 `python -m pip install -e ".[dev]"` 安装测试依赖，再运行 `python -m tests.regression`。常规检查无需 Docker 或 LLM 凭证。使用 `--browser`、`--docker`、`--live-llm` 可启用对应的真实环境检查。安装说明、覆盖范围与新增功能检查清单见 [功能回归指南](docs/REGRESSION.md)。

## 文档

- [功能开发状态与待办](docs/FEATURE_STATUS.md) 当前进度、剩余工作及验收条件
- [持续泛化验证路线图](docs/HARNESS_ROADMAP.md) 目标、待实现能力和验收标准
- `docs/ARCHITECTURE.md` 架构与核心机制
- `docs/DECISIONS.md` 决策记录（含 E2E 发现的事故与根因）
- `docs/reviews/` 里程碑验收报告
