# 泛化工作台产品交互优化：协调记录

日期：2026-11-23。用户明确授权参考dsh-taskboard、DSH官方workflow/tool/file preview及dsh-cron优化现有实现。范围为真实工作台产品交互，保留后台pipeline、原模型、历史结果及同源安全边界；不制作新模拟原型代替实现。

角色：独立设计/root/design；开发/root/development；独立验收/root/final_acceptance；协调/root。严格G1设计→G2开发→G3独立验收，协调者提供实际浏览器代操作证据、不代签。

目标：任务概览与主用例表格、筛选搜索、稳定用例选中、联动阶段详情与资源日志、LLM过程抽屉；五类交付保留归档。解释渐进披露，执行后果/工具结果/未验证范围保持可见。借鉴交互模式，不搬入社区插件的任意代码执行或人工强制done语义。固定同源iframe可保留，本轮不承担DSH provider迁移。

已有工作区前轮改动全部保留，未提交不等于可覆盖。验证应优先使用既有隔离QA数据与新建临时测试目录，不为纯UI修改重复调用真实LLM/ATC。

G1待交接；G2未开始；G3未开始。

## G1 已通过

设计agent交付UX-AC01..12；协调者确认范围与本轮用户授权一致，已交/root/development。现有API保持，前端模块可拆分；若需新增静态资源则维护固定proxy资源白名单并实测DSH加载。主展示按执行事实、工具判定、LLM判断分离，不猜测算子或shape；五类交付保留二级归档。独立/root/final_acceptance已预检，等待G2。

现场读取既有隔离worker8600：仅主题d6a41271870046dbab76d07107360d03，2批2用例。首条为前轮真实转换产物，次条仍仅规划；本轮只复用作为UI读取验证，不能把它记录成再次执行的ATC。

## G2 候选与真实宿主复验

开发 /root/development 完成交互改造和自测，见 development.md；协调者冻结11个实现/测试文件至 candidate-files.json。原验收 /root/final_acceptance 达到使用额度，未完成本轮 G3；替换为独立 /root/ux_acceptance，已独立核对候选散列、33项Python检查及5组Node检查。角色替换不视为原验收通过。

协调者通过真实DSH 3080同源iframe复验：主题统计2/1/0/0/0；按计划/失败筛选、文字搜索、清空和刷新保留；筛选隐藏选中项时保留原证据并提示；规划用例不虚构阶段。主题搜索/折叠、空主题、跨主题独立草稿（仅计划与数量）、LLM角色与用例筛选及关闭恢复均符合事实。隔离QA中新建零用例主题仅用于草稿测试，未调用模型或ATC。

资源实测：ir.json展示opset13；Netron展示真实Conv→Relu，放大后跨轮询iframe地址不变；cnn_net_tree.dot文本和SVG图形；atc.log第28行显示end binary code generating。归档可见五类交付和三版历史报告。本轮复用前轮真实OM，不声称重新执行ATC或验证精度。

UX-QA01：首次320px发现外层横向溢出，退回开发修复grid最小宽度；复验正文305px/滚动宽305px，表格独立横向滚动，已恢复正常桌面视口。

最终AC10复验发现预览跨轮询关闭后焦点落到无关LLM按钮。G3暂缓，交独立开发补位 /root/ux_focus 小修；原开发额度耗尽，不能冒充其继续签署。修复前快照保留 candidate-before-focus.json。由 /root/ux_acceptance 独立复验修复，不由协调者自签。

## 焦点修复复验

/root/ux_focus 完成并停止写入，见 focus-fix.md；最终11项候选散列已更新，修前快照保留。独立验收者再次运行5组Node、检查稳定证据key和主题隔离，并核对最终11散列一致。

真实DSH重载后打开已完成用例atc.log第28行证据，预览跨轮询后Escape，activeElement准确返回同一日志行按钮，focus-key为task/file/line组合；选中仍为dcca1bdc。资源详情仍展示JSON/ONNX/DOT/OM，正常视口。浏览器最终状态已确认；协调者将此行为证据交独立验收，不自签G3。

## G3 最终交付

独立 /root/ux_acceptance 签署通过，见 acceptance.md：UX-AC01..12全部通过，UX-QA01/02均保留首次失败和复验记录。5组Node在焦点修复后再通过；33项Python全套此前通过，纯前端修复没有新增后端行为。最终11文件散列一致。本轮未重复LLM/ATC调用；SS928验收到转换，仿真与精度仍未执行。PLAN按实际完成范围更新，覆盖矩阵、停止/恢复等仍为后续。
