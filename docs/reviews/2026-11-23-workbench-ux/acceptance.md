# 工作台操作导航优化：独立验收

- 日期：2026-11-23；验收 agent：`/root/ux_acceptance`，与设计 `/root/design`、开发 `/root/development` 不同。
- 设计来源：[design.md](design.md)；开发交接：[development.md](development.md)。前任 `/root/final_acceptance` 额度受限后由本人接手，本文不冒称前任检查为本人完成。
- 候选：基线 `a0f71c1d353863d3c489332ba60774dc240e8ee4` 上未提交工作区，以 [candidate-files.json](candidate-files.json) 的11项SHA256锁定。本人的逐文件独立核对全部一致。
- 环境：Windows仓库、WSL Ubuntu20.04、Node24.22.3、项目Python venv。真实DSH3080/worker8600行为由协调者 `/root` 操作并提供记录；本人独立读取实际源码、运行测试和判断，不冒称亲自操作浏览器。

## 逐项结论

| 标准 | 结论 | 实际证据 | 阻断 |
|---|---|---|---|
| UX-AC01 | 通过 | 检查index/app/proxy保留既有API与同源入口，固定增加state.mjs；代理测试通过。协调者真实DSH加载候选成功。无新增执行控制API。 | 否 |
| UX-AC02 | 通过 | 草稿函数独立测试通过；协调者实测主题搜索无结果/恢复、侧栏收起、空主题与原主题独立草稿及选项恢复。 | 否 |
| UX-AC03 | 通过 | state.mjs及测试区分工具失败与suspected、按task去重；中性及未知状态不计失败。实际主题显示2/1/0/0/0。 | 否 |
| UX-AC04 | 通过 | 纯函数测试覆盖搜索、批次、五种筛选、稳定失败优先和原数据不变；浏览器空筛选有清除入口。 | 否 |
| UX-AC05 | 通过 | 选中从完整task集合按ID查询；隐藏只提示不替换。协调者重载后planned+5,7查询与同一用例恢复；清除仍保持ID。 | 否 |
| UX-AC06 | 通过 | timeline仅映射attempt/stage_results/analysis；planned测试为空。浏览器planned无模型或虚构阶段；工具结果与LLM独立呈现。 | 否 |
| UX-AC07 | 通过 | 文件归属/类型与固定资源代理独立检查通过；协调者真实确认ir.json/opset13、DOT隔离iframe含1个SVG、日志第28行end binary code generating；本地Netron真实图、放大和轮询保持亦已证实。 | 否 |
| UX-AC08 | 通过 | role/task过滤源码检查；协调者实测Analyst+指定task得1条，Escape返回openCalls。未提供reasoning明确不可用。 | 否 |
| UX-AC09 | 通过 | 五类归档从同一groups投影，真实5入口与v1/v2/v3报告可达；默认执行/仅计划/全部planned沿用原API，Python回归覆盖计划和快照。未将ATC称精度通过。 | 否 |
| UX-AC10 | 通过 | 1280并列布局及320复验305=305，表格仅内部滚动。首次证据入口焦点失败已返修；最终候选真实DSH跨轮询后Escape返回相同atc.log第28行证据按钮，selected仍为原task。独立补丁与针对测试通过。 | 否 |
| UX-AC11 | 通过 | 独立草稿/连接/render测试通过；轮询不重建preview。协调者实测Netron src/token保持、筛选/选中重载恢复、跨主题草稿保持。 | 否 |
| UX-AC12 | 通过 | 新旧Node5脚本和Python33测试通过；未引入人工审批或cron；本验收独立于开发，未修改生产实现。 | 否 |

## 本人独立检查

已读取AGENTS、SPEC、ARCHITECTURE、PLAN、DEVELOPMENT_WORKFLOW、设计与开发交接，并检查app.js、index.html、style.css、state.mjs及proxy.js。代理静态资源只允许固定Map，保留宿主admission、loopback worker、路径/方法限制和CSP；没有任意文件加载器。纯投影不做后端状态迁移，详情按稳定ID取证，文本进行转义。

命令从Windows调用WSL，结果如下：

```text
/home/wyb/.nvm/versions/node/v24.22.3/bin/node --test /mnt/d/wyb/mgv/tests/test_workbench_state.mjs /mnt/d/wyb/mgv/tests/test_workbench_draft.mjs /mnt/d/wyb/mgv/tests/test_workbench_connection.mjs /mnt/d/wyb/mgv/tests/test_workbench_render.mjs /mnt/d/wyb/mgv/tests/test_dsh_proxy.mjs
# 5 passed, 0 failed
/home/wyb/.nvm/versions/node/v24.22.3/bin/node --check /mnt/d/wyb/mgv/harness/workbench/app.js
# exit 0
/home/wyb/.local/share/mgv/venv/bin/python -m pytest -q /mnt/d/wyb/mgv/tests
# 33 passed in 2.55s
```

使用PowerShell Get-FileHash核对候选清单11项，全部匹配。本轮没有调用真实LLM或ATC；浏览器使用既有隔离主题`d6a41271870046dbab76d07107360d03`的前轮真实转换和planned用例，不把既有OM记录成再次编译。新建0task空主题只用于交互验证。历史真实链路/报告哈希证据参见[前轮最终验收](../2026-11-22-workbench/final-acceptance.md)，本轮不重新宣称执行这些集成步骤。

## 缺陷与复验

| 编号 | 首次观察 | 修复及复验 | 状态 |
|---|---|---|---|
| UX-QA01 | 协调者320px首次实测body clientWidth305、scrollWidth658，表格固有宽度传播到页面。 | 开发加入minmax(0,1fr)、grid子项min-width0及独立滚动容器；本人检查未用body overflow:hidden遮掩。协调者最终实测305=305，表格内部横滚，且重载后仍满足。 | 已复验关闭 |
| UX-QA02 | 协调者从概览atc.log第28行证据打开预览，轮询后Escape返回无关openCalls。原始证据按钮未提供稳定focus key。 | 独立开发`/root/ux_focus`补稳定task/file/line key及主题身份；本人审查源码、复跑5项Node、核新11项hash通过。协调者真实DSH重载后重复相同流程，activeElement准确为原证据按钮，selected未变。 | 已复验关闭 |

## 最终门禁

**G3通过。** UX-AC01..12在本轮设计边界内均通过，UX-QA01/02保留首次失败记录且已修复复验，无开放阻断。最终版本为更新后的candidate-files.json：app.js SHA256 `24ccfa00589d9c701140a65ddbbb5ac99af7e9e6042885f5cee42cc453b35e8a`，11项实际文件哈希均由本人重新核对一致；QA02修复后5项Node脚本再跑全部通过。Python33测试在本轮候选执行通过，QA02仅客户端焦点与测试变更，未重复无关后端测试。

最终真实宿主复验由协调者提供：DSH重载修复候选，从已完成用例概览打开atc.log第28行，跨轮询后Escape的activeElement对应`evidence-dcca1bdc0c944af8aa210c579d922805-attempt-0/ss928-svp-1_0_6/atc.log-28`，仍选中原task；资源可见ONNX/JSON/DOT/OM。具体代操作记录见[coordination.md](coordination.md)。本结论由独立验收agent判断，不是协调者自签或开发自测签署。

本轮完成呈现和操作导航优化，未新增DSH模型provider桥接、仿真/精度、无限模式、暂停/恢复或跨工具比较；没有重新执行真实LLM/ATC，不将前轮产物冒称本轮新增集成结果。
