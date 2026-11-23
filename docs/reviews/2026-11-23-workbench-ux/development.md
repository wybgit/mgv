# 工作台操作导航优化 — 开发交接

开发 owner：`/root/development`；纯投影/测试辅助：`/root/development/ux_state`。依据 `/root/design` 的 G1，独立验收由 `/root/final_acceptance` 负责。当前是开发候选，未自签通过。

本轮只改真实产品呈现，不修改执行器、领域API、历史模型/日志或模拟原型。`harness/workbench/index.html`、`app.js`、`style.css` 重组为概览、主用例表及详情；新增 `state.mjs` 处理纯投影。代理仅增加固定 `state.mjs` 资源及JS媒体类型。使用文档同步 `docs/WORKBENCH.md`。

| 标准 | 改动与交接证据 |
| --- | --- |
| UX-AC01 | 继续使用真实DSH slot/同源iframe与既有API；未新增暂停/重跑/单项执行。协调者已重启DSH验证state.mjs加载及真实主题。 |
| UX-AC02 | 主题搜索、收起/恢复、当前高亮；草稿按主题保存。切主题显示加载状态，避免旧表与新草稿混读。 |
| UX-AC03 | 五项真实统计；工具失败与疑似bug正交、按用例去重，中性状态不算失败。口径见可键盘展开帮助。投影测试覆盖混合状态。 |
| UX-AC04 | 用例标题/意图/规格搜索，全部/待执行/运行/工具失败/疑似bug及批次筛选，默认稳定失败优先，用户排序保留。空结果可清除筛选。 |
| UX-AC05 | 按task ID联动详情，筛选隐藏选中项明确提示并保持原证据身份；选择和搜索/排序保存在标签页会话。 |
| UX-AC06 | 详情概览/资源/日志；timeline只投影真实attempt/stage_results/analysis，不补不存在的成功阶段。工具事实与LLM判断分别展示。 |
| UX-AC07 | 文件名+类型+所属用例，完整路径可聚焦展开；ONNX/IR JSON/DOT/日志沿用安全预览并可放大。DOT加入同用例资源。 |
| UX-AC08 | 全局LLM抽屉，活动数与总调用数口径明确，按角色/用例过滤，任务级调用不归属假用例；非流式/reasoning不可用说明保留。 |
| UX-AC09 | 五类归档下移为默认折叠二级入口；生成表单渐进披露，提交成功收起。全部planned执行按钮常驻概览，原默认执行/仅规划/报告不可变/ATC-only不变。 |
| UX-AC10 | 851px以上主表与详情并列，常见DSH宿主宽度可用；详情内部滚动，窄屏上下布局、表内横滚。预览/抽屉原生dialog，关闭恢复稳定焦点。尺寸与键盘由协调者/独立验收实测。 |
| UX-AC11 | 不再因为行按钮有焦点而跳过更新；状态继续刷新并按focus key恢复焦点。表格筛选/选中、草稿、展开持续保留；预览frame不由轮询重建，旧断连恢复与错误区分仍在。 |
| UX-AC12 | 旧草稿/连接函数测试仍可执行，新增纯投影和聚焦行更新测试；未重复真实LLM/ATC，真实证据复用前轮隔离QA数据。 |

## 开发自测

```text
wsl -d Ubuntu-20.04 -- bash -lc 'cd /mnt/d/wyb/mgv; source /home/wyb/.nvm/nvm.sh; node --check harness/workbench/app.js; node tests/test_workbench_state.mjs; node tests/test_workbench_draft.mjs; node tests/test_workbench_connection.mjs; node tests/test_workbench_render.mjs; node tests/test_dsh_proxy.mjs'
```

上述脚本分别通过，覆盖统计、失败/bug分离、稳定排序过滤与ID、文件归属、事实时间线、草稿/选项恢复、连接恢复不吞操作错误、聚焦行不冻结轮询、代理路径/认证。HTML解析检查55个ID无重复。测试不模拟真实ATC成功，不调用真实模型。

## 协调者观察（不替代独立验收）

协调者已在真实DSH1280宿主观察并列主表/详情、planned筛选隐藏选中仍保留身份、planned详情无模型/工具/阶段、Netron就地放大、LLM双过滤与关闭焦点，模型token/src在轮询后不变。新建0task的“交互验收空主题”及无匹配搜索通过。浏览器最终版本与320px、草稿/展开、DOT连续路径等证据由coordination和acceptance记录。

## 限制

- 详情事实时间缺失时标“未记录”，不伪造生成耗时或算子/shape。没有新增覆盖百分比或跨工具比较。
- 不新增后台能力、任务级恢复/暂停或DSH模型provider桥接；现有配置边界不变。
- Netron/DOT/JSON安全后端未改；离线许可与限制继续沿用前轮记录。
- G2冻结后如有阻断，需更新源码身份并独立复验，不能复用旧hash签通过。
