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
- `/new` 提交验证任务，并勾选可复用的测试场景。内置场景包括边界值和常用参数，可添加包含多条 Prompt 的场景。
- `/jobs/:id` 查看用例列表，分析覆盖缺口，或用补充 Prompt 生成候选用例。勾选确认后，候选用例会加入现有任务并执行。任务使用已选场景的提交时配置。场景用例的名称带有场景前缀，在该任务内唯一。
- `/jobs/:id/overview` 查看执行状态、阶段结果、精度与 AI 归因。
- `/jobs/:id/cases/:cid` 查看流水线、产物、IR 图和日志。LLM 日志可切换输出内容与模型返回的思考内容。编辑用例 Prompt 后可从头执行，旧轮次仍可查看。
- `/settings` 配置 LLM、验证开关、工具链和并发池。

## 文档

- `docs/ARCHITECTURE.md` 架构与核心机制
- `docs/DECISIONS.md` 决策记录（含 E2E 发现的事故与根因）
- `docs/reviews/` 里程碑验收报告
