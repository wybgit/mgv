# SS928 最小真实流程：独立验收

- 验收 agent：`/root/acceptance`，独立于设计 `/root/design` 和开发 `/root/development`。
- 设计来源：[design.md](design.md)。开发交接：[development.md](development.md)；开发汇总：[evidence.json](evidence.json)。
- 日期：2026-11-22，时区 Asia/Shanghai。基线提交为 `a0f71c1d353863d3c489332ba60774dc240e8ee4`，已由本 agent 独立执行 `git rev-parse HEAD` 核对；本轮脚本与记录为未提交改动，以脚本 SHA256 锁定本轮验收版本。
- 实现版本：`scripts/smoke_atc.py` 的 SHA256 经独立核对为 `afda1d876cfb0c9f95ed856f58cbfd1a108ef4b126f33ffac433de3978057277`，与正式开发交接一致。
- 本 agent 未修改实现，只检查证据、重新执行真实 ATC 并编写此报告。

## 门禁结论

**本轮 G3 通过。** SS-AC01..08 均通过，无未关闭阻断项。

需要分别表达两个结论：

1. **最小 ATC 转换通过**：本日开发运行及独立复执行均真实退出 0，生成 7,381 字节 OM，哈希一致。
2. **本次末尾分析成功**：开发运行实际获得 Intern-S2 响应，`source=llm`、`bug_assessment=unlikely`；本 agent 独立核对其 3 条文件、行号和摘录均真实存在。该结论仅针对本次日志，不证明软件不存在缺陷。

官方包已在本机缓存，本轮是重新核验并复用，**没有重新下载大包**。本次产物和执行时间来自 2026-11-22 的新目录，没有将昨日结果代替本轮验收。

## 逐项结论

| 标准 | 结论 | 独立检查与证据 | 阻断项 |
|---|---|---|---|
| SS-AC01 | 通过 | 本 agent 重新计算缓存包大小 261588349 字节及 SHA256，与设计指定预期值一致；独立请求官方 HEAD 返回 200、长度一致、ETag 相符；package.json 明示缓存复用 | 无 |
| SS-AC02 | 通过 | 独立执行 Docker version、image inspect、容器内 atc --version 和 cat /etc/os-release；核对开发 environment.json。镜像确为 Debian12 开发 base，不是厂商 Ubuntu 环境验收 | 无 |
| SS-AC03 | 通过 | 独立 ONNX full_check；标准域 opset13、节点 Conv→Relu；DSL 副本哈希与仓库样例一致，内置转换器重建字节与产物一致；FP32 [1,3,8,8] 输入 BIN 为 768 字节，与 NPZ 逐值一致且位于 [-1,1] | 无 |
| SS-AC04 | 通过 | 核对本日 result.json 真实 argv、不可变镜像 ID、ATC 退出 0、非空 OM 及哈希；再使用新的独立目录运行真实 ATC，仍退出 0 且 OM 哈希相同 | 无 |
| SS-AC05 | 通过 | 本日开发/验收输出各为独立目录；核对历史关键产物前后指纹及实际文件；独立查询本轮容器已不存在。再次指定已存在开发目录时脚本拒绝，所有已有文件哈希不变 | 无 |
| SS-AC06 | 通过（真实分析成功） | 独立核对 analysis-call-status 的 attempted/json_response_received/validated_analysis、metadata 的实际模型 Intern-S2、analysis.json 和响应文件；3 条引用逐一与日志原文匹配，未改写 ATC 结果 | 无 |
| SS-AC07 | 通过 | 开发运行和独立复执行均明确 simulation=not_run、accuracy=not_run；未运行仿真或精度比较 | 无 |
| SS-AC08 | 通过 | 三个独立角色记录完整；本 agent 扫描 81 份源码/本次运行文本，实际配置凭据全文命中 0，运行文本常见 sk-key 模式命中 0；报告不记录明文密钥 | 无 |

## 本日运行与关键身份

### 开发运行：含真实末尾 LLM 分析

- 输出：`/home/wyb/.local/share/mgv/smoke-atc-20261122-4d829ba8`。
- 运行 ID：`08b171228ff94e98b205882f47086850`。
- 北京时间：2026-11-22 **16:17:23 至 16:17:39**；原始 UTC 时间为 run.json 中 `08:17:23.668129+00:00` 至 `08:17:39.075560+00:00`。
- 本 agent 独立核对 `artifact-manifest.json` 中的 **29 项**产物大小和 SHA256，全部一致。

### 独立复执行：真实 ATC，不重复调用 LLM

- 新输出：`/home/wyb/.local/share/mgv/smoke-atc-acceptance-20261122-47ebda87`。
- 运行 ID：`f297a18f28074dce84f2069eb4f354ca`。
- 实际脚本退出 0、ATC 退出 0、`conversion_passed`、OM 7,381 字节。
- 此次没有传入 `--analyze`，因此 analysis 为 null；不能将它写成第二次 LLM 成功。末尾分析验收依据为开发本日真实调用及独立逐条证据核对。
- `--previous-run` 指向开发本日目录；运行后历史关键产物仍 unchanged。

### 包、镜像与工具

| 项目 | 本 agent 实际核对值 |
|---|---|
| 官方来源 | `https://hispark-obs.obs.cn-east-3.myhuaweicloud.com/SVP_NNN_PC_V1.0.6.0.tgz` |
| 缓存路径 | `/home/wyb/.cache/mgv/toolkits/SVP_NNN_PC_V1.0.6.0.tgz` |
| 包大小 | 261588349 字节 |
| 包 SHA256 | `bc299b05b20b583f50ad8695502f7f1e30b4cdbd4635b0ba63e19849b071b314` |
| 官方 HEAD | 200；Content-Length=261588349；ETag=`6d5cceae128c021f9e2683c5608c03a2-13` |
| Docker | client=28.0.1，server=28.0.1 |
| 镜像完整 ID | `sha256:39bc100e8b7c1a2cfebc3c5a3ac953e4db79e360e50ac5d2a5b69bb804e3fdde` |
| 镜像标签 | PC1.0.6.0，CANN6.10.T01.030.B600，SVP_NNN，atc-only |
| ATC 实际输出 | `Mapper Version 1.0.0.0_B010 (PICO_1.0) 25082217214ed1745(CPU) (INST_2.0.9)` |
| 容器操作系统 | Debian GNU/Linux 12 (bookworm) |

本报告中的包哈希是本轮实际计算并与已记录预期值比较的结果，不冒称厂商额外发布的数字签名。

### 产物哈希

| 文件 | SHA256 |
|---|---|
| source-dsl.json | `cbef84325533b38972aa3e8ad0149028dd73368900af574fbb167c7eea0e0ec5` |
| model.onnx | `e43decff0295318b18feb1fec59771473897ff5ee4bfd3d2439afe7185101793` |
| input-0.bin | `80af408217f0d6e7060298986113dc33271317f2340deef25e836477403b2395` |
| atc/model.om | `69e749fc82f3afb8618af9e0105e17935268af1fbaea6530493d228537a337bb` |

两次本日真实转换的 OM 哈希相同。主 ATC 日志 740 字节，另保留 mapper_debug.log、校准参数、网络点图等文件。

## 实际检查记录

以下由本 agent 执行，不以开发总结代替：

```text
sha256sum <官方缓存包>
stat -c "%s bytes" <官方缓存包>
docker version --format "client={{.Client.Version}} server={{.Server.Version}}"
docker image inspect mgv/ss928-atc:1.0.6.0 --format <仅输出身份/标签>
docker run --rm --network none mgv/ss928-atc:1.0.6.0 atc --version
docker run --rm --network none mgv/ss928-atc:1.0.6.0 cat /etc/os-release
```

另以 Python urllib 独立请求官方 HEAD；未再次下载包。独立 Python 断言脚本检查 ONNX、DSL、NPZ/BIN、29 项产物清单、历史指纹、日志引用和容器缺席，全部通过。

真实复执行命令（由 subprocess argv 调用，无 shell 动态命令拼接）：

```bash
/home/wyb/.local/share/mgv/venv/bin/python /mnt/d/wyb/mgv/scripts/smoke_atc.py \
  --output /home/wyb/.local/share/mgv/smoke-atc-acceptance-20261122-47ebda87 \
  --previous-run /home/wyb/.local/share/mgv/smoke-atc-20261122-4d829ba8
```

复执行完成后，又向已存在的开发目录调用同一脚本：退出 1、FileExistsError，调用前后所有已有文件 SHA256 不变，没有再次执行 ATC。

回归检查 `.venv\Scripts\python.exe -m pytest -q`：**20 passed in 3.38s**。`git diff --check` 无空白错误。

## 末尾分析证据核对

开发调用请求模型 `intern-latest`，实际 metadata 为 **Intern-S2**；响应与校验均成功，判断为“未发现缺陷迹象”。以下摘录在本次真实日志指定行存在：

| 文件 | 行 | 实际摘录 |
|---|---|---|
| atc/atc.log | 8 | `[begin compile]` |
| atc/atc.log | 28 | `end binary code generating` |
| atc/mapper_debug.log | 253 | `[INFO][StartMapper][322] Mapper process complete!` |

分析仅解释本次转换日志。转换状态仍由真实返回码及 OM 产物检查决定，没有由 LLM 改写。

## 缺陷与边界

本轮未发现需要退回开发的阻断缺陷，无实现修复/复验循环需要补写。

这是固定 Conv+Relu、单输入 FP32 的最小真实转换验收；不是自然语言规划/生成、DSH 页面、多输入/多类型、广泛算子覆盖或厂商 Ubuntu 环境验收。**仿真和精度始终未执行。**
