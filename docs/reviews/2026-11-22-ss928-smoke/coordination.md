# SS928 最小真实流程：协调记录

日期：2026-11-22。用户要求下载 SS928 包并跑通最小流程。
基线提交：`a0f71c1d353863d3c489332ba60774dc240e8ee4`；本轮开始时工作区干净。

## 角色与门禁

| 角色 | 独立 agent | 记录 |
|---|---|---|
| 设计 | /root/design | [design.md](design.md) |
| 开发与执行 | /root/development | [development.md](development.md) |
| 独立验收 | /root/acceptance | [acceptance.md](acceptance.md) |
| 协调 | /root | 本文 |

G1：SS-AC01..08 设计已冻结并交给开发。
G2：本日真实执行已完成，[开发交接](development.md)及[evidence.json](evidence.json)已提交。
G3：独立验收通过，SS-AC01..08无未关闭阻断项，见[独立报告](acceptance.md)。

## 协调者本轮预检

以下由协调者实际执行，不冒称为独立验收 agent 的检查。

- 官方包来源：`https://hispark-obs.obs.cn-east-3.myhuaweicloud.com/SVP_NNN_PC_V1.0.6.0.tgz`。
- 本轮 HEAD：HTTP200，Content-Length261588349，ETag为`6d5cceae128c021f9e2683c5608c03a2-13`。
- 缓存路径：`/home/wyb/.cache/mgv/toolkits/SVP_NNN_PC_V1.0.6.0.tgz`。
- 重新计算的SHA256：`bc299b05b20b583f50ad8695502f7f1e30b4cdbd4635b0ba63e19849b071b314`，与已记录下载值一致。本次明确复用缓存，不重复下载大包；该值不是声称厂商另行发布的校验和。
- 镜像inspect：`sha256:39bc100e8b7c1a2cfebc3c5a3ac953e4db79e360e50ac5d2a5b69bb804e3fdde`。
- 实际容器命令：`docker run --rm --network none mgv/ss928-atc:1.0.6.0 atc --version`。
- 版本输出：`Mapper Version 1.0.0.0_B010 (PICO_1.0) 25082217214ed1745(CPU) (INST_2.0.9)`。

## 结论边界

只执行 DSL→ONNX→输入/校准BIN→真实Docker ATC→OM/日志及末尾日志分析，不包含DSH UI、自然语言规划、仿真、板端或精度验证。
旧成功目录不覆盖，也不以昨日OM替代本日执行。完整结论等待开发交接与独立验收。

## 本日执行观察

开发新输出目录：`/home/wyb/.local/share/mgv/smoke-atc-20261122-4d829ba8`。
协调者直接读取本轮run.json、analysis-call-status.json和input-check.json，观察到：

- 实际执行时间为2026-11-22T08:17:23Z至08:17:39Z（北京时间16:17:23至16:17:39）。
- conversion_status=conversion_passed，OM为7381字节，SHA256=`69e749fc82f3afb8618af9e0105e17935268af1fbaea6530493d228537a337bb`。
- FP32输入shape为[1,3,8,8]，预期与实际BIN大小均为768字节。
- 分析调用attempted=true、json_response_received=true、validated_analysis=true；source=llm，bug_assessment=unlikely，evidence_count=3。
- historical_unchanged=true；simulation和accuracy均为not_run。

这些是协调者读到的本轮结果，不代替验收 agent 对模型、哈希、日志、证据和清理的独立核查。

## 独立复验与交付

验收 agent 独立重算包和29项产物清单、检查ONNX/输入/日志引用/镜像与版本/清理，并在`/home/wyb/.local/share/mgv/smoke-atc-acceptance-20261122-47ebda87`再次真实执行ATC。两次本日OM均7381字节且SHA256一致。
现有输出目录再次调用被拒绝，旧文件哈希不变；独立凭据检查81个源码/运行文本无实际密钥匹配；20项pytest通过。
转换门禁和真实LLM日志分析门禁分别通过。此结论仅为ATC-only最小模型实测，不扩展成仿真、精度、板端或全面算子覆盖结论。
本轮代码及记录留在本地工作区；没有执行GitHub推送。
