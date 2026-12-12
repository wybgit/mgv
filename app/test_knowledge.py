"""ATC test scenarios adapted from the Ascend C test-design references."""

BASELINE = "基线与有效边界"
CUSTOM = "自定义"
SOURCE = "Ascend C 算子测试设计（ascendc-st-design）"
TENSOR = "Tensor 测试因子知识库"
PARADIGMS = "算子计算范式知识工程"
FACTORS = "测试因子映射规则"

# Fingerprints of the exact representative fixtures recorded in docs/REGRESSION.md.
REFERENCE_MODELS = {
    "03ba2c067b29db7ee8462225831408a14a63a4c020684c0b31753d560cd3ac2b": "broadcast",
    "73867f1da58a601030a6a943a857ccf6c3eff76514ad3ddcb1bcc361d7ad50ae": "pool-edge-windows",
    "3a88c68d66d9012b7d037c7abd6db4e0bbf5607b532a5dbe0b7bf08247bad8e6": "pad-modes",
    "5c5d4f5a93a4a42e9e6c98b414479e0abb64d53481c240349f3773539d369483": "resize-grid",
    "1a71682cd2ee48f6733f67b018822446ecb2461cadf2ecc96cf6334f6ddccc14": "matrix-contract",
    "2c0469a5eff8aa4747af43d4daca0ff0f1ccebd49cd925106a6ca3478930c505": "softmax-range",
    "63a3b17300b61fb4ab6c2a417f6e22f4219c6bf69d5cf1c62f34b785e877c773": "gather-indices",
}


def _scenario(key, category, name, reference, prompt, expected, *, conv_harness=False, operators=""):
    return {
        "id": key, "category": category, "name": name, "source": f"{SOURCE} · {reference}",
        "scope": "operator" if operators else "general", "operators": operators.split(),
        "prompts": [prompt], "expected": expected, "validation": "draft", "conv_harness": conv_harness,
    }


SCENARIOS = [
    _scenario("near-boundary", BASELINE, "临界相邻值", TENSOR,
              "从用户范围内挑出一个可验证的阈值及其相邻合法值，如通道对齐或下采样输出变化位置。每个用例固定其他因素。",
              "分别核对实际输出形状和精度，记录阈值两侧覆盖情况。", conv_harness=True),
    _scenario("shape-aspect", "形状与规模", "非方形与单位轴", TENSOR,
              "对支持空间维度的图，覆盖不同高宽及长度为 1 的合法空间轴。保持批次、通道和用户指定的结构不变。",
              "空间轴顺序和输出形状符合声明。", conv_harness=True),
    _scenario("shape-scale", "形状与规模", "元素量与分辨率分段", FACTORS,
              "按原需求给定的上下界和预算选择小、中、大的合法输入。优先用户明确指定的分辨率端点，避免超出内存和模型规模约束。",
              "记录计划与已执行的规模分段，并保留每档的形状与精度证据。", conv_harness=True),
    _scenario("rank-singleton", "形状与规模", "张量秩与单位维", TENSOR,
              "仅在选定算子允许不同输入秩时比较合法秩或单位维位置。禁止生成空维、不受支持的标量输入或隐式修改模型接口。",
              "ONNX 推断形状和参考推理的输出秩相符。"),
    _scenario("channel-alignment", "布局与对齐", "通道对齐与尾块", TENSOR,
              "在用户允许的通道范围内覆盖对齐点和尾块。以相邻合法通道数区分整块和余数，保持 group 整除并匹配权重维度。",
              "分别验证转换、仿真输出形状和精度。", conv_harness=True),
    _scenario("axis-layout", "张量变换", "维度换序与形状还原", PARADIGMS,
              "用户允许布局变换时，用合法的 Transpose 排列和可逆 Reshape 链覆盖轴重排。以不对称维度避免轴交换不可见。",
              "按明确排列核对输出元素与形状。", operators="Transpose Reshape"),
    _scenario("reshape-boundary", "张量变换", "Reshape 与 Flatten 交接", PARADIGMS,
              "对已有形状变换链验证元素总数守恒、flatten 轴及下游输入匹配。使用显式合法目标形状，不把空数组当作标量形状。",
              "参考推理与仿真输出形状一致，保留重排前后的张量形状。", operators="Reshape Flatten"),
    _scenario("sliding-window", "卷积与池化", "滑窗、填充与步长", PARADIGMS,
              "对原需求中的 Conv 或 Pool 覆盖合法滑窗参数。优先上下左右非对称填充、边缘窗口和 stride/dilation 组合，保留有效输出尺寸。",
              "按算子公式独立核对输出高宽，再验证参考推理和精度。", conv_harness=True,
              operators="Conv MaxPool AveragePool"),
    _scenario("group-channel", "卷积与池化", "分组卷积与深度卷积", FACTORS,
              "在用户允许修改 group 时覆盖 group=1、合法多组或 depthwise。输入输出通道均须与分组约束和权重布局相符。",
              "确认分组、权重规格及不同通道上的输出数值。", conv_harness=True, operators="Conv"),
    _scenario("broadcast", "逐元素与广播", "逐元素与广播", PARADIGMS,
              "对需求中的 Add、Mul 等覆盖等形及单位维广播，通过不同轴上的广播和可区分输入数据检查广播方向。",
              "验证广播轴与输出形状，逐输出比较数值。", operators="Add Mul Sub Div"),
    _scenario("reduction-axis", "归约", "归约轴与维度保留", PARADIGMS,
              "对用户要求的 Reduce 类算子覆盖合法轴、等价负轴或 keepdims 分支。使用各轴长度不同的张量和非对称采样。",
              "核对轴语义、返回秩及参考数值。", operators="ReduceSum ReduceMean ReduceMax ReduceMin"),
    _scenario("index-selection", "索引与选择", "索引与选择边界", PARADIGMS,
              "对原图中的 Gather、ArgMax、TopK 等选取首尾合法位置或合法 k 边界。索引用确定性初始化，涉及并列时按算子契约判定。",
              "校验索引数据类型、输出形状和参考选择结果。", operators="Gather ArgMax TopK"),
    _scenario("matrix-contract", "矩阵运算与线性层", "MatMul 与 Gemm 收缩维", PARADIGMS,
              "对需求中的 MatMul 或 Gemm 验证非方形矩阵和合法转置属性。固定输出维时单独改变收缩维，核对 bias 广播与数据方向。",
              "核对 M/K/N 维和输出形状，记录仿真误差。", operators="MatMul Gemm"),
    _scenario("bounded-range", "数值与精度", "零值、符号与有限幅度", TENSOR,
              "覆盖全零、含正负的小幅值或需求规定的合法有限边界。比较精度时保留同源输入；避免在通用场景默认引入 NaN 或 Inf。",
              "按任务精度策略比较参考和仿真数据，并说明零范数输出的判定。"),
    _scenario("cast-dtype", "类型转换与量化", "数据类型转换", FACTORS,
              "在用户允许混合类型时，用白名单 Cast 覆盖可表示的典型值和转换边界。显式声明输入输出类型，按 ONNX 契约选取域。",
              "核对输出 dtype 及转换后的数值。", operators="Cast"),
    _scenario("softmax-range", "激活与归一化", "Softmax 数值稳定性", PARADIGMS,
              "仅针对用户要求的 Softmax 或注意力子图，覆盖分数近似相等和有限幅度差明显的输入，固定归一化轴。",
              "对照参考推理检查归一化和逐输出精度。", operators="Softmax"),
    _scenario("cnn-cascade", "级联与网络结构", "CNN 残差与多分支", PARADIGMS,
              "在要求的 CNN 结构内覆盖合法的 Conv、激活、池化或残差路径。残差分支维度要可相加，尺度变化时只添加需求允许的投影。",
              "核对汇合点形状、全链路输出和精度。"),
    _scenario("mha-cascade", "级联与网络结构", "MHA 计算链", PARADIGMS,
              "在用户要求的注意力结构中覆盖 QKᵀ、缩放、Softmax 与 V 聚合。检查头数、序列轴、转置方向及实际输出。",
              "用 GT 和仿真对照注意力输出形状与数值。"),
    _scenario("ffn-cascade", "级联与网络结构", "FFN 与残差", PARADIGMS,
              "在原需求允许的 FFN 图中覆盖扩维投影、指定激活、降维投影和可选残差。中间宽度与最终接口分开记录。",
              "核对中间扩维、最终回投影和残差输出精度。"),
]


def _test_case(key, category, name, operators, points, expected, *, planning_enabled=True):
    return {
        "id": key, "category": category, "name": name, "operators": operators.split(),
        "scope": "operator" if operators else "general",
        "source": "mgv 算子测试设计 · ONNX 语义", "prompts": points, "expected": expected,
        "validation": "draft", "conv_harness": False, "planning_enabled": planning_enabled,
    }


SCENARIOS += [
    _test_case("resize-grid", "采样与空间变换", "Resize 插值与像素坐标", "Resize", [
        "在同一非对称梯度输入上验证 nearest 的坐标映射和半点取整，固定 mode，只改变一个坐标或取整属性。",
        "覆盖静态 NCHW 的非整数空间缩放或宽高缩放比例不同的 linear 插值。opset 13 使用 X、ROI、scales 三个输入，scales 为四维比例，固定批次和通道比例为 1。",
    ], "核对输出尺寸、端点和内部插值点；记录采用的坐标规则。"),
    _test_case("pad-modes", "采样与空间变换", "Pad 非对称边界", "Pad", [
        "用常量模式覆盖非对称前后填充。opset 13 将前半段为各轴起始、后半段为各轴结束的 pads 作为 int64 输入；空间区填充与原始内容可区分。",
        "在需求允许时分别检查 edge 与 reflect，使用可区分的边缘值并选取合法正填充，尤其避免 reflect 填充超出原尺寸。",
    ], "核对输出形状、四角和内部原区域的映射。"),
    _test_case("pool-edge-windows", "卷积与池化", "池化窗口与计数规则", "MaxPool AveragePool", [
        "对非方形静态输入选取跨过填充边界的池化窗口，固定尺寸后仅比较合法的 ceil_mode 或 stride 配置。",
        "在明确的 AveragePool 用例中比较 count_include_pad 的两种取值，给定可手算的边缘窗口并保留同源输入。",
    ], "核对边缘窗口、输出尺寸和平均值的分母。"),
    _test_case("slice-stride", "索引与选择", "Slice 负索引与反向步长", "Slice", [
        "用可逐元素追踪的数据覆盖非末轴截取、负 starts/ends 和非单位步长。opset 13 将 starts、ends、axes、steps 作为 int64 输入。",
        "在用户允许反向切片时使用负 steps，选择可手算且输出非空的范围，检查端点包含关系。",
    ], "检查轴、结果长度和元素顺序。"),
    _test_case("gather-indices", "索引与选择", "Gather 轴与重复索引", "Gather GatherElements", [
        "在同一正尺寸数据上覆盖首尾、合法负索引与重复索引，索引用固定整数数组，输出能识别重排和重复。",
        "对于 GatherElements，保证 indices 与 data 同秩，使用符合约束的非索引轴形状，检查其结果形状等于 indices 形状。",
    ], "逐元素验证索引映射和结果形状。"),
    _test_case("where-mask", "索引与选择", "Where 掩码选择与广播", "Where Equal Greater Less", [
        "用确定性布尔掩码或需求允许的比较算子覆盖真假混合、全真和全假；X/Y 数据类型一致，分支数据可区分。",
        "采用可广播的非等形掩码，在明确的轴上使用长度为 1 的维度，保持输出形状固定并检查逐元素选择。",
    ], "检查两个分支、掩码方向和广播结果。"),
    _test_case("arg-reduce-ties", "索引与选择", "ArgMax 与 ArgMin 并列值", "ArgMax ArgMin", [
        "构造指定轴上存在并列极值的输入，单独改变 select_last_index，覆盖首个和最后一个索引的语义。",
        "固定极值位置后对照正负等价 axis 与 keepdims，优先保留至少一维的输出。",
    ], "逐元素核对 int64 索引和输出秩。"),
    _test_case("topk-pairs", "索引与选择", "TopK 值、索引与排序", "TopK", [
        "使用长度为 1 的 Offline int64 K，覆盖 K=1 与 K 等于轴长，并为非末轴保留可辨认的值分布。",
        "核对 largest、sorted 的语义。保留 Values 和 Indices 两个输出，sorted=0 时检查值索引配对集合。",
    ], "验证输出长度、值索引配对和明确要求的排序。"),
    _test_case("broadcast-cross-rank", "逐元素与广播", "跨秩广播与轴对齐", "Add Mul Sub Div Where", [
        "覆盖 [2,3,4] 与 [4] 的尾轴对齐，以及 [2,1,4] 与 [1,3,1] 的双向广播，选取与原需求一致的算子。",
        "采用可区分的非交换运算输入并避免零除，确保输入顺序和广播方向能在输出中体现。",
    ], "显式验证尾轴对齐、输出形状与采样位置。"),
    _test_case("concat-split-roundtrip", "张量变换", "Concat 与 Split 分段还原", "Concat Split", [
        "对不同大小的分段沿已知轴拼接，再按原始段长拆分。opset 13 的显式 split 长度使用 int64 输入，其和等于所选轴长。",
        "保持非拼接轴一致，比较同一轴的正索引和负索引写法。保留分段输出及对应顺序。",
    ], "核对各分段尺寸、排列和重组后的数值。"),
    _test_case("expand-tile-pattern", "张量变换", "Expand 与 Tile 重复语义", "Expand Tile", [
        "Expand 使用可广播的目标形状作为 int64 输入，覆盖单位轴扩展与适用时的前导维补齐。",
        "Tile 使用与输入秩相同的正整数 repeats，选择一个非末轴重复，输入位置应具有独立可辨认值。",
    ], "检查广播和块重复的不同元素排列。"),
    _test_case("squeeze-axis-remap", "张量变换", "Squeeze 与 Unsqueeze 轴变换", "Squeeze Unsqueeze", [
        "只移除合法单位轴，用显式 Offline int64 axes 输入。插入多个单位轴时使用不重复的合法轴并固定预期输出秩。",
        "按需求覆盖负轴并通过正轴等价配置核对形状和数值，避免生成 0D 输出。",
    ], "检查秩、单位轴位置以及张量元素守恒。"),
    _test_case("mixed-reduce-axes", "归约", "多轴归约与轴类型", "ReduceSum ReduceMean ReduceMax ReduceMin", [
        "使用各轴长度不同的形状覆盖非连续多轴归约和 keepdims。opset 13 的 ReduceSum 使用 int64 axes 输入，ReduceMean/Max/Min 使用 axes 属性。",
        "比较正轴和负轴的等价结果，使用可手算的固定小张量并避免 0D 输出。",
    ], "核对输出秩、轴集合和归约数值。"),
    _test_case("numeric-domains", "逐元素与广播", "Log、Sqrt 与 Div 合法值域", "Log Sqrt Div", [
        "以确定性正数、1 和接近零的合法值测试 Log；Sqrt 覆盖零与正数；Div 固定非零除数并包含正负符号。根据原需求选择对应分支。",
    ], "核对有限输出、符号和可手算的参考值。"),
    _test_case("activation-regions", "激活与归一化", "分段激活零点与饱和区", "Relu LeakyRelu PRelu HardSigmoid Clip Sigmoid Tanh", [
        "在同一小张量中构造负数、零、阈值附近和饱和值，针对目标激活比较分段输出。PRelu 测试明确允许的标量等效或逐通道斜率广播。",
        "对 Clip 使用 opset 13 的可用阈值输入，保持 min 小于 max。检查在阈值上以及阈值两侧的结果。",
    ], "核对阈值附近、零点、饱和区和广播方向。"),
    _test_case("gemm-bias-transpose", "矩阵运算与线性层", "Gemm 转置与偏置广播", "Gemm MatMul Add", [
        "使用互不相同的 M/K/N。固定 A 和 B 的逻辑矩阵，显式设置转置及 alpha/beta；在有偏置的任务里覆盖合法的 C 广播形状。",
        "用户同意做等价验证时，对照单个 Gemm 和 MatMul 加法链，预先明确两个子图如何共享参数与输入。",
    ], "核对逻辑矩阵方向、输出形状、偏置及数值误差。"),
    _test_case("conv-bn-reference", "卷积与池化", "Conv 与 BatchNormalization 推理", "Conv BatchNormalization Relu", [
        "固定卷积权重，用非恒等的逐通道 scale、bias、mean 和正方差覆盖推理态 BN，显式设置 epsilon。可在需求允许时检查激活接续。",
        "用户要求做等价验证时，使用按通道折叠参数的 Conv 作为参考；记录实际图和逐输出精度。",
    ], "核对参考等价性、通道映射和实际编译仿真输出。"),
    _test_case("lstm-states", "循环网络", "LSTM 初始状态与方向", "LSTM", [
        "分别验证显式非零初始状态、反向遍历及双向模式，按所选 opset 核对门顺序。以小序列保留 Y、Y_h、Y_c 的参考值。",
    ], "确认可选输入与多输出的完整映射后再进入平台规划。", planning_enabled=False),
    _test_case("quantization-parameters", "类型转换与量化", "量化尺度、零点与粒度", "QuantizeLinear DequantizeLinear", [
        "独立比较 per-tensor 与合法 axis 的 per-channel 配置，用对称与非对称零点构造饱和、半步舍入及反量化误差检查。",
    ], "需先支持量化算子及直接可用的目标平台量化证据。", planning_enabled=False),
    _test_case("zero-dim-and-scalar", "形状与规模", "空张量与 0D 标量", "", [
        "检查空外交维、零收缩维和标量参与广播等场景，分别记录预期的输出形状、合法空结果或对应的阶段拒绝。",
    ], "需要表示并验证 0D、零维度长度与端到端空输出。", planning_enabled=False),
    _test_case("expected-rejection", "异常与预期拒绝", "非法组合与预期拒绝", "", [
        "每例只违反一条规则，例如广播不兼容、越界 axis、非法 group 或 K 超界。明确预期拒绝阶段与错误类别，保留其余输入合法。",
    ], "需要独立的负向测试判定流程。", planning_enabled=False),
    _test_case("dynamic-shape-range", "形状与规模", "动态形状范围与绑定", "", [
        "区分符号维共享、最小/典型/最大 profile、越界输入和编译产物的实际形状绑定。按编译器和 SoC 分别记录。",
    ], "需先验证动态维定义、编译配置和多形状执行能力。", planning_enabled=False),
]
