# IR JSON DSL 1.0

继承原有 Case_Name、Case_Purpose、Framework、Opset、Model_Inputs、Model_Outputs、Nodes。
Nodes 仍使用 Node_Name、Op_Type、Inputs、Outputs、Attributes；输入使用 Name、Shape、Data_Type、Data_Format、Data_Range、Data_Value。

## 规范
- DSL_Version=1.0，标准域 Opset=13。使用 `onnx.defs.get_schema(name,13,"")` 获取生效定义，而不是只找 since_version=13。
- 新生成 Shape 为整数数组，标量 []，兼容读取旧逗号字符串；不得默认填未知维度为1。
- Online 是运行时模型输入或节点间边；Offline 是 initializer。名称即连接身份，保留 Model_Inputs/Outputs 顺序。
- Data_Value 数量严格匹配 shape，禁止 np.resize 或数据错误后静默随机替换。
- Data_Range 是随机生成范围，Seed 固定；生成后模型权重和实际输入必须落盘，重放使用文件而非再次抽样。
- 可选缺失输入保留 Name=""，不压缩位置。
- 属性类型由schema校验，Type 使用 ONNX INT/INTS/FLOAT/FLOATS/STRING/STRINGS/TENSOR/GRAPH 等。兼容旧 Value/Data_Value。
- schema 不存在、未知属性、缺必需属性或 onnx.checker 失败均为阻断错误。

## 精确解析与复杂类型
旧 DSL 只用范围描述权重会丢失模型数值。内置解析将 initializer 保存为 Tensor_Proto（官方 protobuf JSON，raw_data 为base64），不退化为范围。
ONNX_Value_Info 保存完整类型/shape，支持查看符号维度、sequence 等；自动生成策略仍限定静态张量。
ONNX_Attribute 保存完整 AttributeProto，包括tensor/graph/sparse/type等。复杂属性 Value 可使用官方 protobuf JSON；不运行任意用户代码。
Model_Extras/Graph_Extras 保存producer、metadata、value_info等未被旧字段直接承载的信息。
Tensor_Declarations保存图输入（包括仅被子图捕获的外层输入）；Node_Extras保留节点文档等字段。Extras不能覆盖受DSL拥有的图结构、opset或节点参数。
权威字段优先级：存在 ONNX_Attribute 时它为准确表示；人工修改属性必须同步该字段或移除后改 Value。存在 Tensor_Proto 时需移除后使用 Data_Value 才能改变权重。UI 后续应提供统一编辑操作避免两个值冲突。
不承诺任意 ONNX 无损往返：首版不隐式转换其他opset/custom domain；外部权重、超大模型和控制流执行支持需独立验收。

## 三种支持范围
1. DSL 能表达/解析；2. ONNX检查和参考后端能执行；3. ATC支持。三者分别报告，不能混为一种“支持”。
算子schema自动覆盖不是“所有算子已完成执行验证”。稀疏initializer、嵌套图、可选/sequence等复杂模型需要针对性测试，未实测必须标注。
