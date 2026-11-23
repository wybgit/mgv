# 真实 DSH 工作台独立验收

验收 agent：`/root/acceptance`；设计：`/root/design`；开发：`/root/development` 及其辅助 agent；协调与浏览器代操作：`/root`。基线提交 `a0f71c1d353863d3c489332ba60774dc240e8ee4`，本轮修改未提交，以 `g2-files.json` 锁定候选源码。

**当前门禁：返修复验中，尚未签署通过。** 本报告保留首次发现与返修记录，不用开发自测替代独立检查。验收未修改实现。上一轮模拟原型不是本轮交付或真实链路证据。

## 已执行的独立检查

- `wsl -d Ubuntu-20.04 -- bash -lc 'cd /mnt/d/wyb/mgv && /home/wyb/.local/share/mgv/venv/bin/python -m pytest -q'`：29 passed，2.25 秒。
- `node --test tests/test_dsh_proxy.mjs`：1 passed；`node --check harness/workbench/app.js`：退出 0。
- PowerShell `Get-FileHash` 比较初次 `g2-files.json`：13 项全部一致。
- 独立 Python stdin 检查真实主题目录：ONNX `full_check=True` 通过，标准域 opset13、Conv→Relu；输入 bin 768 字节；OM 7381 字节，SHA256 `f6b94b3bd6ce09957bd9edf9c3f9dd10cb4391014674d472e406a35facf5aaac`。实际工具结果为 ATC exit 0、conversion_passed；simulation/accuracy 均 not_run。镜像 ID `sha256:39bc100e8b7c1a2cfebc3c5a3ac953e4db79e360e50ac5d2a5b69bb804e3fdde`，工具版本 `SVP_NNN_PC_1.0.6.0/CANN_6.10.T01.030.B600`，完整 argv、清理退出码 0 均已落盘。
- 5 条用例分析证据按文件、行号与摘录逐一匹配。7 次真实 Intern-S2 调用覆盖 Planner、Generator、Reviewer、Analyst、CoverageAnalyst，输出与保存的 JSON 响应语义一致，时间与 request/response 引用存在，非流式、reasoning_available=false。
- v1/v2 manifest 规范 SHA256 均匹配，各 31/36 个证据文件当前 SHA256 全部一致。v1 保持 1 批 1 用例；v2 是 2 批 2 用例，新增用例 planned/0 attempts/无模型目录，覆盖为 unexecuted。v3 新增可读 report.md，包含 manifest SHA 与“仿真与精度未执行”。v3 生成后旧 v1/v2 report.json SHA256 仍分别为 `1863710c4452d86a8b5662c5fa540d533fc21b5e8199857ef56217b1289237fd`、`dd7efcb29098ccde532c625d8bb0e2f17ca520a7a08ed309a41d8a43c73aaed9`；未补写旧报告 Markdown。
- 独立 Flask test client 临时目录反例：路径穿越/编码穿越/符号链接/任意 URL/跨项目 Netron token/未批准资源/重复与外部 query 均拒绝；绝对路径双斜杠先收到框架 308，跟随规范化后拒绝。安全 DOT 返回 SVG 及 sandbox CSP；URL、shapefile、HTML IMG 外部资源均拒绝。
- 独立对真实 DSH3080 发送 `Origin: https://evil.test`：`/mgv/api/projects`、附加外部 URL query、`/mgv/workbench/` 均 403。源码保留宿主 admission 和 worker Origin 校验，没有关闭校验绕过跨源。
- 独立 Node VM 对实际 `action()` 做延迟 Promise 并发两次调用：只有一次提交，释放后 pending 恢复；脚本标签/引号/& 转义通过。此为交互函数检查，不冒称浏览器网络双击实测。

真实数据根目录：`/home/wyb/.local/share/mgv/workbench-qa-20261122/projects/d6a41271870046dbab76d07107360d03`。本轮没有重复调用 ATC；核对的是本轮 UI 触发的真实新产物，而非以前 smoke 样例。

检查脚本曾有两处测试假设错误：把解析后的 JSON output 与原始字符串直接比较，以及转义预期多写反斜杠。修正检查预期后通过，未将其登记为实现缺陷。

## 首次问题与返修

| 编号 | 首次发现与证据 | 状态 |
|---|---|---|
| WB-QA01 | 独立故障注入：t1 covered 引用 `tasks/t2/atc.log`，且省略 t2，仍被接受为 LLM 覆盖分析。需要完整唯一 task 集合与逐 task 证据约束。 | 已退开发，待复验 |
| WB-QA02 | 规则说明只在不可聚焦 span title；键盘无法查看规则 hint。 | 已退开发，待复验 |
| WB-QA03 | 协调者浏览器 320px：body clientWidth305/scrollWidth339，参考上传区域溢出。 | 已退开发，待复验 |
| WB-QA04 | 协调者刷新：草稿保留，但仅计划 true→false、上限1→3，有误执行风险。 | 已退开发，待复验 |
| WB-QA05 | 协调者上传文本伪装 .onnx：500 且只显示内部错误。应 400 可读解析错误，原 reference 不变。 | 已退开发，待复验 |

## 浏览器证据范围

协调者实际代操作观察：DSH 导航及同源 iframe；真实自然语言 plan-only→显式执行→ATC→末尾分析→报告；Netron query 兼容返修后实际 Conv/Relu、输入权重输出图；DOT iframe 中 SVG 与 convolution 文本；日志第28行高亮且关闭按钮保持可见；旧 v1 提示新增1用例1批次，v2 部分报告区分已执行与 planned/0证据。

网络证据有边界：协调者根页资源库存21项均为127.0.0.1:3080，子 frame 的 script/link 地址为本会话相对地址/3080，浏览器 error/warn 空；**这不是覆盖所有子 frame 的完整网络 trace**。独立源检查和响应检查确认禁用 Netron consent/geolocation/telemetry/远程模型启动入口、会话内 fetch 白名单、connect-src self CSP、固定版本9.3.7与MIT许可。最终安全结论需结合两类证据表达，不能声称抓取了全部网络流量。

## 逐条门禁

待返修候选冻结与最终浏览器复验后填写 WB-AC01..14 结论；目前不签署整体通过。
