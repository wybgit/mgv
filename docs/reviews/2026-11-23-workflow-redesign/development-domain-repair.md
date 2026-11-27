# 领域返修接替与 G2 交接

日期：2026-11-26。开发角色：`/root/finish_domain`。原独立设计为 `/root/workflow_design`，独立验收为 `/root/finish_acceptance`；本记录只报告开发和自测，**待独立验收，不签署 G3**。

## 接替范围与事实

原 `/root/generation_audit` 交付领域流程候选；原 `/root/workflow_domain_repair` 在中断前已修自动用例续规划错阶段、编辑未完整校验、配置快照错误，并补到57项Python检查。该部分已有此前独立验收者的复验记录，详见 acceptance.md；本人没有冒称完成其原始修改。

本次先读取 AGENTS、SPEC、ARCHITECTURE、PLAN、G1及现有审查记录，独占 Python领域模块/测试和API文档。未修改宿主/前端或验收记录，未重启8600/8601，也未修改真实QA历史数据。

## 本次返修

1. 零新增原来仅检查existing_evidence非空，任意字符串、字典或外主题引用可冒充依据。与独立验收对齐同主题语义后，新增 `harness/evidence_refs.py`：新设计保存时解析本主题task ID或task内真实文件，拒绝外主题/不存在/路径逃逸/符号链接，保存用例状态/版本快照散列和文件散列。计划中或失败用例仍可复用，但不称验证通过。只校验新保存版本，旧历史不回写。
2. 零新增cases动作直接复用已校验引用，无需再次调用用例生成provider；新增case_links指向已有用例，报告需求关联保留其真实未执行/失败状态，不生成模型或重跑工具。设计提示词升级2.1说明范围和引用格式。
3. 独立验收另重现编辑用例无法被后续生成精确去重：编辑使用整个case散列，生成使用spec/参考hash/用途散列。新增统一 `case_fingerprint`；已有历史任务只读重算，不改旧字段/文件。新设计关联相同身份的最新已有记录，不重复创建或执行。

## 文件与验证

本次修改：`harness/evidence_refs.py`、`harness/workflow.py`、`harness/workbench.py`、`harness/prompts/design.json`、`tests/test_zero_reuse.py`、`docs/API.md`。

新增10项参数化回归，检查不存在/外主题/非法结构/逃逸/符号链接、真实引用快照、零新增无provider/工具、计划与失败状态报告、历史及新编辑精确去重、原文件和任务不改写。没有用mock编译成功宣称真实ATC通过。

完整命令：`wsl -d Ubuntu-20.04 -- /home/wyb/.local/share/mgv/venv/bin/python -m pytest -q /mnt/d/wyb/mgv/tests`，结果 **67 passed in 4.23s**。领域文件的`git diff --check`通过；当时整体检查发现宿主文件末尾空行，已交对应负责人清理，不冒称整体通过。真实DSH原生设计/浏览器与ATC补证由协调者组织，并由独立验收者复核，不能以本记录代替。

## 已知边界与停写

精确去重仍按既有spec/参考hash/用途契约，不承诺自然语言或结构语义去重。一个task版本仍只有一次普通工具运行，分析版本关联其已有run（只有模型错误时可为null）；不新增跨主题复用或跨工具比较。用户模式/环境快照、日志和旧产物保留。

G2交接后本人停止修改生产候选。后续阻断由协调者重新交回开发，当前运行进程需由协调者明确重启加载，避免把旧进程结果当作新候选验收。

## G2 后独立验收退回：续规划重复下发

同日独立验收者进一步重现：续规划成功后源操作仍保留needs_continuation，但缺少续接关系，旧按钮可用新request_id重复调用。协调者明确退回后重新开启开发，不覆盖此前67项候选事实。

修复为锁内建立源`continued_by`和子`resumed_from`，原状态与partial保持不变。同源重复提交返回已有子操作，不新增provider/operation；多段规划只在最新未完成子节点继续，request_id与其他操作冲突仍报错。宿主开发已收到隐藏已续接入口的契约。

新增真实并发提交回归，检查双击只创建一个子节点、三段链、同request_id重放、新request_id重复点击、原partial不变；另验证预算续完后预算又下降，重复点击仍返回已完成子节点而不再调用provider。针对workflow/续接测试25项通过；最终全套结果由停写交接记录补充。未重启真实worker。

最终停写验证：全套Python **68 passed in 3.34s**；领域相关文件diff检查通过。自动零新增流程仍可按既有语义生成覆盖报告（使用LLM分析时属报告调用），不重新生成用例、模型或执行ATC。候选已停写交独立验收。
