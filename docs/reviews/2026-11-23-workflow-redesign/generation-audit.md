# 模型生成链路只读排查

日期：2026-11-23。排查角色：`/root/generation_audit`，不是开发或验收签署。检查本机源码与已有落盘记录；未调用LLM、ATC或修改生产代码。统计不是覆盖充分性证明。

## 当前到底使用了什么模板

当前没有加载上游 `ai_test_json_generator` 的提示词模板，也没有“onnx2json prompt”接入。`harness/service.py` 调用项目自有 `dsl.IR_GUIDE`；`harness/models.py`仅转引此常量。ONNX→JSON是本地编解码逻辑，不调用大模型。

现有Generator系统提示含一个Relu样例、字段与权重/连接规则、opset13、静态张量限制、2,000,000元素上限。真实失败请求的系统提示共1053字符。用户上下文为task、按文本筛选的operator_schemas、参考模型摘要、previous_error、保留目标修复要求。没有版本化模板文件、级联few-shot、逐字段输出shape推导说明或先前失败IR。

本机上游 `/home/wyb/AI_tools/ai_test_json_generator` 存在：

- `ai_json_generator/prompts/op_testcase.prompt`：算子参数、测试点、构图模式、连接规则、IR要求、附加要求分槽。
- `web_tool/shared/templates/cascade_template.prompt.txt`、`graph_template.prompt.txt`：级联/图结构模板。
- `ai_json_generator/data_files/IR_JSON_FORMAT.md`（5759字节）、`onnx_operators.csv`、graph_patterns等数据。
- `retry_testcase.prompt`与上游streaming客户端。

不建议原样复制：上游存在“适当opset”表达、输出首尾标记，与当前固定opset13/ONLY JSON契约冲突；“所有Online输入都列Model_Inputs”对当前将中间连接也描述为Online的DSL容易误导。应吸收完整格式、结构与示例思路，依据本项目编解码建立版本化兼容模板；不能因采用上游名义绕过当前严格约束。

## 可核实样本与分母

检查 `/home/wyb/.local/share/mgv/data` 和 `workbench-qa-20261122` 的5个project目录，合计8个task（含两个空主题）。全部非空批次配置mode=llm。

| 范围 | task数 | 首次有效模型 | 模型失败 | 网络/中断 | 尚未执行 |
|---|---:|---:|---:|---:|---:|
| 两个数据目录合计 | 8 | 5 | 1 | 1 | 1 |
| 新近主题 `2403b9b08b1a4c79b2b86b33355e9f37` | 4 | 3 | 1 | 0 | 0 |

新近主题4个已执行用例中3个首轮有效、1个三轮均失败；即该主题75%按task首次/最终模型有效。不能把它概括为工具整体成功率。合计5有效/7启动执行也不能当纯模型成功率，历史timeout/interrupted必须独立统计。已有模型有效记录不等同ATC转换或精度通过。

历史任务 `5fd9e3330dd24712a0e7a4c4ff8cb344` 的两次attempt记录均为read timeout，最终interrupted。当前代码把URLError/TimeoutError/OSError直接上抛，因此该旧记录不能未经版本追溯就指认为现代码必然把网络错误计入修复预算。

## 已证实的失败与不足

### 1. Conv输出shape计算错误，修复连续重复同错

新近失败task `b9385288fcbd40f38868bcde4470203e`：输入[1,3,7,9]、权重[2,3,5,5]、kernel5、stride2、pads[1,1,1,1]、dilation1、无bias。正确输出空间为[3,4]，即输出[1,2,3,4]；三次IR都写成[1,2,2,3]，Relu沿用此错误shape。ONNX full_check报 inferred3 vs declared2。

这是生成模型自身的错误，不是ATC软件bug。三轮response metadata均finish_reason=stop，completion_tokens650/348/352，不能归因于输出截断。attempt1/2确实收到相同previous_error，但没收到previous_ir、具体张量字段路径和正确推导说明；无法证明单一提示词改动一定解决，但已有重试策略没有修正本样本。

### 2. schema检索存在真实误命中

选择逻辑对title+spec全文做算子名大小写不敏感正则匹配，取catalog排序前16项。上述Conv+Relu请求实际schemas=[Conv,Relu,Size]，Size由kernel_size中的下划线边界误命中。更复杂需求可能缺少中文别名识别或被16项截断；后两者是代码风险，本样本未证实因此失败。

`operator_catalog()`有inputs/outputs/属性描述/type_constraints，但没有算子整体doc、形状推导公式或属性默认值。Conv属性列表本身不能确保模型正确推导输出尺寸。

### 3. LLM输出错误分类不充分

`_llm()`保存finish_reason后直接json.loads，不先判断length/truncation；plan预算2048、generate预算最多4096。长设计/级联模型存在预算风险，但当前失败样本不是length原因。解析错误、响应截断、协议错误、意图不符、DSL结构错误、shape/type错误应独立记录，不能混入一个“生成失败”指标。

### 4. 当前不支持真正流式

请求没有stream=true，响应通过json.load等待全部完成；calls记录streaming=false，前端events也是状态轮询。当前UI不能展示真实token流。新增流式需处理provider协议、delta顺序、部分输出持久化、断线重连/游标、结束原因及最终JSON校验；不能把最终字符串切片计时显示冒充流式。

## 建议的有证据修复路径

1. 先将测试需求、测试设计、结构化用例分成独立版本化模板。设计应列覆盖维度、边界/排除项、证据需求和理由；用例明确算子结构、输入/权重/属性、预期输出shape推导及测试意图，AI决定合理数量。数量由平台资源预算保护，用户无需填写本批上限。
2. Generator采用完整兼容DSL契约+按结构选择单算子/级联/分支few-shot。opset13 schema来自结构化算子清单，不从自然语言任意子串猜测。对每个遗漏schema显式报告。
3. 模型修复附原IR、结构化错误类别/张量名/字段路径、ONNX报错及不变需求；保留每版。对本Conv样本新增离线回归断言，确认错误shape可定位并要求修正，禁止修改用户指定输入/卷积参数掩盖错误。不要静默改图。
4. 形状与类型由确定性检查辅助，输出计算说明供LLM修正；如要将中间shape交给推导，必须明确定义DSL兼容策略并保存推导前后证据，不能无声覆盖用户显式shape。
5. 每次调用记录template_id/version/hash、请求长度、检索schema、finish_reason、tokens、失败阶段；分别展示首轮模型有效率、有限修复后有效率、网络失败、意图不符及ATC转换率。基于更广且固定的算子/级联样本评估，不以4条样本证明改善。
6. 流式与最终结构化解析分离：流式仅呈现API实际返回的文本/可公开reasoning摘要，最终完整响应校验后才提交设计/用例/IR版本。中断输出不得作为完整模型。

证据入口：`harness/service.py`（LLM、plan、execute）、`harness/dsl.py`（operator_catalog、IR_GUIDE）；具体失败目录为上述QA主题的`tasks/b938.../attempt-0..2/`，含generate-request/response/metadata、ir.json及error.log。原始日志与凭据不复制入本报告。
