"""算子白名单参考文本（注入 generator 提示词）。"""

OPERATOR_REF = """Conv(kernel_shape,strides,pads[,dilations,group]) | Relu | BatchNormalization(epsilon)
Add | Sub | Mul | Div | Min | Max | Pow | Abs | Exp | Log | Sqrt | Floor | Ceil | Neg
MatMul | Gemm(alpha,beta,transA,transB) | MaxPool(kernel_shape,strides,pads) | AveragePool(同左)
GlobalAveragePool | Concat(axis) | Split | Reshape | Flatten(axis) | Transpose(perm)
Squeeze | Unsqueeze | Identity | LeakyRelu(alpha) | Sigmoid | Tanh | Softmax(axis)
Dropout(ratio=0) | Pad(mode=constant) | Slice | Clip | PRelu | Elu | Selu | HardSigmoid
ReduceMean/Sum/Max/Min(axes,keepdims=0) | Cast(to) | Shape | ConstantOfShape
Expand | Tile | Where | Equal | Greater | Less | Not | And | Or
ArgMax(axis) | ArgMin(axis) | TopK | LSTM | Resize
约束提醒：Conv 输入 NCHW、权重 OIHW、可选 bias [O]；分组属性名为 group（单数，非 groups），省略时为 1；MatMul 两输入最后两维要构成矩阵乘；Softmax/Concat/ArgMax 必须给 axis；多输入算子所有输入都要有 Data_Format 定义。"""
