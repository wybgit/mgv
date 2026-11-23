# 后端开发交接

开发辅助 agent：`/root/development/backend`；2026-11-22。这是开发自测，不代替独立验收。

新增 `harness/workbench.py`、`workbench_api.py`；修改 `service.py` 的真实 LLM 调用包装、终态报告和忙状态；`web.py` 仅注册新增路由。未改历史模拟原型。

LLM 每次实际调用生成脱敏记录，含角色、调用/批次/用例 ID、模型、开始结束时间、running/completed/failed/interrupted、实际 JSON 输出。非流式明确标注；仅实际 API 字段提供 reasoning 时标为可用。调用失败同样收尾落盘。重启将失联调用与报告标为 interrupted。

全部排队/运行用例收尾后自动生成覆盖报告。报告以独立 ID/递增版本保存 manifest（需求批次、深拷贝用例及逐工具结果、环境配置、文件 SHA256）后才调用 LLM。新批次不覆盖旧 manifest。LLM 覆盖解释必须引用快照内用例和文件且不得改变程序事实；错误降级为确定性覆盖表，不改变转换结果。仅规划可以手动生成 partial 报告。执行/报告忙状态阻止追加需求和并发手动报告。

路由：GET `calls`、`events`（真实调用状态轮询，无伪造 token 流）、`reports`、`reports/{report_id}`、`deliverables`；POST `reports`（202+ID）。均位于 `/api/projects/{id}/`。现有 Origin 校验保留。五类交付索引从原始领域数据投影，关联项目文件路径与已有批次/用例。

验证：`.venv/Scripts/python.exe -m pytest -q`，24 passed。新增测试覆盖旧报告不变/哈希匹配、追加需求快照隔离、未执行 partial 报告、分析伪造覆盖降级、实际 transport 失败记录和凭据脱敏、API Origin 与 report_busy。现有有效模型 ATC 拒绝不回炉及配置快照测试仍通过。

限制：本辅助 agent 未调用真实 LLM/ATC、未运行浏览器，不将单元故障注入视为真实转换验收。事件接口是完整真实记录的轮询投影；不是逐 token 流。当前报告在单后台 worker 内完成，不是分布式服务。没有声明无限组合覆盖完备。
