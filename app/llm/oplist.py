"""算子白名单参考文本（注入 generator 提示词）。"""

OPERATOR_REF = """Conv(kernel_shape,strides,pads[,dilations,group]) | Relu | BatchNormalization(epsilon)
Add | Sub | Mul | Div | Min | Max | Pow | Abs | Exp | Log | Sqrt | Floor | Ceil | Neg
MatMul | Gemm(alpha,beta,transA,transB) | MaxPool(kernel_shape,strides,pads) | AveragePool(同左)
GlobalAveragePool | Concat(axis) | Split | Reshape | Flatten(axis) | Transpose(perm)
Squeeze | Unsqueeze | Identity | LeakyRelu(alpha) | Sigmoid | Tanh | Softmax(axis)
Dropout(ratio=0) | Pad(mode=constant) | Slice | Clip | PRelu | Elu | Selu | HardSigmoid
ReduceSum(axes 为第二个输入) | ReduceMean/Max/Min(axes 属性) | Cast(to) | Shape | ConstantOfShape
Expand | Tile | Where | Equal | Greater | Less | Not | And | Or
Gather(axis) | GatherElements(axis) | ArgMax(axis,keepdims,select_last_index) | ArgMin(同左) | TopK | LSTM | Resize
约束提醒：Conv 输入 NCHW、权重 OIHW、可选 bias [O]；分组属性名为 group（单数，非 groups），省略时为 1；MatMul 的矩阵内积维须一致，前导批次维按 ONNX 广播；Gemm 仅用二维输入；Softmax/Concat/ArgMax 明确给 axis；多个输入按正确顺序给出完整的张量声明。"""
