# SS928 最小真实流程：开发交接

- 状态：**待独立验收**。下面是本轮开发与执行证据，不代签验收通过。
- 开发 agent：`/root/development`。
- 设计来源：[design.md](design.md)，设计 agent `/root/design`，由协调者 `/root` 冻结任务单后执行。
- 修改范围：仅 `scripts/smoke_atc.py` 与本工作项的开发/证据记录；未改领域核心、DSL、ATC 适配器或业务接口。
- 脚本交接 SHA256：`afda1d876cfb0c9f95ed856f58cbfd1a108ef4b126f33ffac433de3978057277`。

## 本轮执行结果

本轮重新核验并复用已经下载的官方包，没有重复下载大包。新目录中真实完成：

**固定 Conv+Relu DSL → 内置 ONNX 构建与检查 → FP32 BIN → Docker ATC → 真实 Intern 日志分析。**

| 项目 | 本轮结果 |
|---|---|
| 运行 ID | `08b171228ff94e98b205882f47086850` |
| 新证据目录 | `/home/wyb/.local/share/mgv/smoke-atc-20261122-4d829ba8` |
| 时间（北京时间） | 2026-11-22 16:17:23 至 16:17:39 |
| 时间原始记录 | `2026-11-22T08:17:23.668129+00:00` 至 `2026-11-22T08:17:39.075560+00:00` |
| 模型 | 标准域 opset13，Conv+Relu，严格 ONNX 检查通过 |
| 输入 | FP32，`[1,3,8,8]`，768 字节，形状与字节数匹配 |
| ATC | 真实退出码 0，`conversion_passed` |
| OM | 7,381 字节，SHA256 `69e749fc82f3afb8618af9e0105e17935268af1fbaea6530493d228537a337bb` |
| 末尾分析 | 真实响应模型 `Intern-S2`，分析 `source=llm`、`bug_assessment=unlikely`，3 条已校验日志引用 |
| 容器清理 | 适配器清理返回 0；本轮容器查询不存在 |
| 历史产物 | 昨日烟测目录的 result、ONNX、OM、ATC 日志运行前后指纹相同 |
| 仿真 / 精度 | 均为 `not_run`，没有执行和精度通过声明 |

汇总数据见 [evidence.json](evidence.json)，精确产物哈希以外部证据目录中的 `artifact-manifest.json` 为准。

## 逐项交接

| 标准 | 实现与本轮证据 | 开发检查结果 |
|---|---|---|
| SS-AC01 | `package.json`：官方来源、复用路径、261588349 字节、重新计算 SHA256 与预期匹配；官方 HEAD 本轮返回200、长度一致 | 完成，交独立核验 |
| SS-AC02 | `environment.json`：WSL Ubuntu20.04、Docker28.0.1、镜像完整ID、ATC版本与容器OS | 完成；明确是 Debian12 开发base，不声称厂商Ubuntu环境验收 |
| SS-AC03 | `source-dsl.json`、`onnx-check.json`、`model.onnx`、`input-manifest.json`、`input-check.json`、`input-0.bin` | 完成；模型由项目内置转换器构建，不调用外部irjson_model |
| SS-AC04 | `result.json`：真实Docker argv、镜像ID、退出0；`atc/model.om`、`atc/atc.log`、`atc/mapper_debug.log` | 完成；OM非空、SHA256已记录 |
| SS-AC05 | 新唯一路径、`run.json`、`historical-before.json`、`historical-after.json`、`cleanup-check.json` | 完成；容器不再存在；历史指纹不变；对已有输出目录重复调用被拒绝 |
| SS-AC06 | `analysis-call-status.json`：attempted=true、json_response_received=true、validated_analysis=true；`analysis-metadata.json`：Intern-S2、finish_reason=stop；`analysis.json` | 本轮真实分析成功，原ATC结果未改写；引用3条实际日志 |
| SS-AC07 | `result.json` 和 `run.json` 中 simulation/accuracy 均为not_run | 完成，未运行仿真或精度 |
| SS-AC08 | 本交接文件、设计与待独立验收报告；凭据仅从项目外环境引用读取 | 完成开发部分；实际密钥匹配扫描20份运行文本文件，命中0；最终结论由独立验收给出 |

## 脚本改动

保留旧的默认 ATC 烟测行为，新增显式参数：

- `--package`：读取并核验官方缓存包，记录来源、大小、SHA256 与本轮 HEAD；哈希错误不启动转换。
- `--analyze`：在 ATC 后复用既有 `harness.analysis.analyze` 和服务端 `llm`，不运行模型生成、不引入新客户端；只读取环境凭据。
- `--previous-run`：只读记录历史关键产物指纹，运行后再次比较。

增加 DSL 副本、环境身份、输入字节数、OM 指纹、清理查询、真实分析调用状态与产物清单。输出目录继续使用 `exist_ok=False`，不能覆盖已有运行。

## 实际运行命令

在 WSL 中使用项目外环境凭据（不在命令中填写密钥）：

```bash
source /home/wyb/.config/mgv/intern.env
cd /mnt/d/wyb/mgv
/home/wyb/.local/share/mgv/venv/bin/python scripts/smoke_atc.py \
  --output /home/wyb/.local/share/mgv/smoke-atc-20261122-4d829ba8 \
  --package /home/wyb/.cache/mgv/toolkits/SVP_NNN_PC_V1.0.6.0.tgz \
  --previous-run /home/wyb/.local/share/mgv/smoke-atc-20261121 \
  --analyze
```

该命令已完成；此目录已经存在，重跑必须换新目录。

其他实际开发检查：

- `python -m py_compile scripts/smoke_atc.py`：通过。
- `python scripts/smoke_atc.py --help`：新参数正常呈现。
- `git diff --check -- scripts/smoke_atc.py`：退出0。
- 对本轮已有输出目录再次调用脚本：返回非0且为 FileExistsError；调用前后 `result.json` 字节未变，未再次运行 ATC。
- 在已加载项目外凭据的进程中比对20份运行JSON/日志/文本，实际密钥全文命中0；仅输出数量与命中文件名，没有输出密钥。

## 环境与证据边界

- 官方包 SHA256：`bc299b05b20b583f50ad8695502f7f1e30b4cdbd4635b0ba63e19849b071b314`。
- Docker镜像：`mgv/ss928-atc:1.0.6.0`，实际按不可变ID执行：`sha256:39bc100e8b7c1a2cfebc3c5a3ac953e4db79e360e50ac5d2a5b69bb804e3fdde`。
- ATC显示：`Mapper Version 1.0.0.0_B010 (PICO_1.0) 25082217214ed1745(CPU) (INST_2.0.9)`；包内 CANN标签为6.10.T01.030.B600。
- 容器OS为Debian12开发环境；WSL宿主为Ubuntu20.04。此次结果不能替代厂商推荐Ubuntu环境、多输入/多类型、所有算子组合的兼容性验收。
- 本轮是确定DSL的小模型烟测，没有验证自然语言规划/模型生成、DSH UI、仿真或精度。
- LLM的“未发现疑似bug”只针对本轮实际日志，不证明软件不存在缺陷。

## 修复交接记录

尚无验收退回项。后续如有阻断缺陷，在此保留首次结论并追加修复与复验交接，不覆盖本次产物。
