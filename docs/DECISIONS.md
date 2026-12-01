# 决策记录

| # | 决策 | 日期 | 依据 |
|---|---|---|---|
| D1 | 前端构建式（Vite+Preact signals），dist vendored 由后端直出 | 2026-11-30 | 内网离线约束；signals 细粒度订阅根治 v2 innerHTML 整页重渲染丢滚动 |
| D2 | UI 范式「管线即界面」（promptfoo 结果网格 × GitHub Actions 管线） | 2026-11-30 | 用户对 mgv/mgv2 官僚流程+黑盒执行不满意 |
| D3 | asyncio 资源池并发（llm=4/docker=2, HotSemaphore 热调） | 2026-11-30 | stage 级持池而非 case 级，LLM 慢而 docker 重 |
| D4 | 失败分诊：generator_fault 回炉 / suspected_defect 保留现场 | 2026-11-30 | 工具核心价值是发现 ATC 缺陷，非掩盖 |
| D5 | mindcmd oneclick 一次产出 om+仿真（atc_compile/funcsim 两 stage 共享产物） | 2026-11-30 | 减半容器启动；funcsim stage 读 oneclick 报告不重复起容器 |
| D6 | oneclick 命令不带 --soc_version | 2026-11-30 | mindcmd oneclick 不识别该参数（实测 oneclick onnx -h） |
| D7 | 重启恢复 = jobs 表骨架 + 事件历史回放重建 cases/stages | 2026-11-30 | 事件溯源：events 表即唯一事实；曾发现仅改 DB 状态导致内存空、API 404 |
| D8 | npu/input_pkg 每次强制刷新（rmtree+copy） | 2026-11-30 | 重跑时 onnx_build 产出新模型，旧包残留致 ATC 编译错配（cosine 0.71 事故） |
| D9 | 前端路由 Route 组件不在渲染期写 params signal | 2026-11-30 | 渲染期写 signal → 无限重渲染阻塞 JS（E2E 定位）；改为 matchRoute 派生 |
| D10 | /jobs 重定向 /（列表页在根路径） | 2026-11-30 | E2E 发现 /jobs 直接落 SPA 兜底空 main |
| D11 | 比对只取首个输出张量 | 2026-11-30 | M1 简化；多输出模型 known-limitation |
| D12 | 取消传播 = stage 边界 token 检查 + 容器 finally rm | 2026-11-30 | 早期取消被误路由进回炉循环（case.retry×3 事故）已修 |
| D13 | 容器内产物 chmod a+rwX（用户可删） | 2026-11-30 | docker 以 root 写 bind mount，用户 rmtree 失败留残留 |
