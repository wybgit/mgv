# mgv3 架构说明

ATC（NPU 模型转换工具）泛化测试工具 v3。自然语言 → LLM 拆解 → IR JSON DSL → ONNX → golden 推理 → 容器内 ATC 编译+funcsim → 精度比对 → AI 归因，失败自动回炉。

## 总体结构

```
浏览器 (web/dist, Preact signals)
   │  REST(快照/操作) + SSE(事件流, ?since=续传)
   ▼
FastAPI (8600)
   ├── api/jobs.py      提交/取消/暂停/重跑/删除/下载
   ├── api/events.py    SSE 事件流
   ├── api/artifacts.py 产物查看 (npy统计/bin预览/json)
   ├── api/settings.py 配置读写 + LLM 连通测试
   ├── core/events.py   EventStore — SQLite append-only, 单写者+fanout
   ├── core/runner.py   JobManager — stage 链调度/回炉/取消/恢复
   ├── core/pools.py    HotSemaphore 资源池 (llm=4, docker=2)
   ├── llm/             httpx 流式客户端 + 提示词 + JSON 修复
   ├── dsl/             IR schema 校验 → ONNX 构建 → golden
   ├── stages/          plan/generate/ir_check/onnx_build/golden/atc_compile/funcsim/compare/analyze
   └── tools/           NpuTool 适配器 (MindcmdTool: docker oneclick)
```

## 核心机制

### 事件溯源
- `events` 表自增 id 即全局游标；`EventStore` 单写者任务串行落库后 fanout 订阅者
- SSE `GET /api/events?job_id=&since=`：先回放再 live tail，15s 心跳；前端持久化 cursor 断线重连
- 快照 API 附 `last_event_id`，前端先快照再增量（幂等 reducer：id ≤ cursor 丢弃）

### 执行模型
- case 级 7 stage：`generate(llm池) → ir_check → onnx_build → golden → atc_compile(docker池) → funcsim(docker池) → compare`；job 级 `plan → analyze`
- 失败分诊：
  - `generator_fault`（ir_check/onnx_build/LLM JSON 失败）→ 错误注入回炉，attempt+1，预算默认 3
  - `suspected_defect`（ATC 拒绝/funcsim 崩溃/余弦<0.95）→ 保留现场不回炉（工具核心价值）
- 取消：CancelToken 在 stage 边界检查；docker 容器 `mgv3-*` finally 必删；LLM 侧超时控制
- 重启恢复：`recover_on_startup()` 从 jobs 表 + 事件历史重建 jobs/cases/stages；running → interrupted

### 落盘
```
data/jobs/<job_id>/
  cases/<case_id>/attempt_<n>/
    generate/{prompt.md,llm_raw.txt,ir.json}
    onnx_build/{model.onnx,input/*.npy+bin}
    golden/golden/Y.npy
    npu/{input_pkg/,workspace/…/atc/release/*.om,dump/funcsim/trap/*.bin,report.json}
    compare/report.json
  analysis/{verdict.json,llm_raw.txt}
```

### 并发
- `ResourcePools.llm` (Semaphore 4)、`.docker` (Semaphore 2)，设置页热调
- 多 case 并行 gather，stage 级持池；docker 容器 `--network=none --cpus 4 --memory 8g`

## 关键设计决策

见 `docs/DECISIONS.md`。

## 已知限制与后续设计

- ONNX 导入（F-80）支持结构摘要与内嵌权重的静态 FP32 原样验证。动态形状、外部权重包和自定义算子等价改写仍需扩展。
- 自动泛化轮次、平台能力验证和知识库的后续设计见 [持续泛化验证路线图](HARNESS_ROADMAP.md)。
