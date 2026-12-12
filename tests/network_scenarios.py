"""Network topologies shared by the generated E2E and controlled-model checks."""

SCENARIOS = {
    "cnn": """LeNet 风格 CNN 分类链，严格保持完整级联。X=[1,3,16,16]；Conv W1=[4,3,3,3] 四边 pad=1
→ Relu → MaxPool(kernel=2x2,stride=2) → Conv W2=[8,4,3,3] 四边 pad=1
→ Relu → GlobalAveragePool → Flatten(axis=1) → Gemm(W3=[8,5], transB=0)，Y=[1,5]。Conv/Gemm 无偏置。""",
    "residual_cnn": """ResNet 风格残差块。X=[1,4,8,8] 经 Conv W1=[4,4,3,3] pad=1 → Relu →
Conv W2=[4,4,3,3] pad=1，第二个 Conv 结果与原 X 做 Add，再 Relu 得 Y=[1,4,8,8]。
两个 Conv 均 stride=1、无偏置。保留原始 X 的跳接。""",
    "mha": """双头自注意力 MHA 的核心，输入顺序 Q、K、V，三者均为 [1,2,4,4]（B,H,T,D）。
K 经 Transpose perm=[0,1,3,2]，Scores=MatMul(Q,K转置)，Mul 的第二个输入直接声明为 Offline FP32，
Shape="1"，Data_Value=0.5，不生成 Constant 节点。
沿末轴 Softmax(axis=-1)，再 MatMul(概率,V) 输出 Y=[1,2,4,4]。
保留两个头以及两次 MatMul。此用例输入已经投影和分头，无需再加入投影层。""",
    "ffn": """Transformer 前馈网络 FFN 加残差，X=[1,4,8]。
MatMul(X,W1=[8,16]) → Add(B1=[16]) → Relu → MatMul(W2=[16,8]) → Add(B2=[8]) →
与原 X 做残差 Add 得 Y=[1,4,8]。B1/B2 为离线偏置。使用两次 MatMul 保持序列维，不用二维 Gemm 替代。""",
    "transformer": """Transformer 编码器的投影式双头 MHA 与 FFN 级联（该基线省略 LayerNorm 和 mask）。
X=[1,4,8]，对 X 独立进行 Q/K/V 线性投影，各自 MatMul 权重 [8,8]。
每个投影 Reshape 至 [1,4,2,4] 再 Transpose [0,2,1,3] 得 [1,2,4,4]。
K 再交换最后两轴；QK^T 做 MatMul、Mul(形状 [1]、值 0.5)、Softmax(axis=-1)，再 MatMul 概率与 V。
上下文 Transpose [0,2,1,3]、Reshape [1,4,8] 合并头，经输出 MatMul 权重 [8,8] 后与 X 做残差 Add 得 R。
R 接 FFN：MatMul 权重 [8,16]、Relu、MatMul 权重 [16,8]，再与 R 做残差 Add，输出 Y=[1,4,8]。""",
}


def network_prompt(name):
    return (
        f"级联 E2E · {name}，只规划一个用例，保留整条图与全部分支。"
        "ONNX opset 13，输入和权重 FP32，Reshape 的 shape 为离线 INT64 常量。"
        "仅列实际运行时输入，权重用 Data_Range=[-0.1,0.1]，输入用 Data_Range=[0.1,0.8]。"
        + SCENARIOS[name]
    )


def network_ir(name):
    shapes = {}
    nodes = []
    model_inputs = []

    def tensor(key, dims, **fields):
        shapes[key] = {"Name": key, "Shape": ",".join(map(str, dims)), "Data_Type": "float32", **fields}
        return key

    def input_(key, dims):
        model_inputs.append(tensor(key, dims, Data_Format="Online", Data_Range=[0.1, 0.8]))
        return key

    def weight(key, dims):
        return tensor(key, dims, Data_Format="Offline", Data_Range=[-0.1, 0.1])

    def node(op, inputs, out, dims, **attrs):
        tensor(out, dims)
        nodes.append({"Node_Name": out + "_node", "Op_Type": op, "Inputs": [shapes[key] for key in inputs],
                      "Outputs": [shapes[out]], "Attributes": attrs})
        return out

    def conv(source, key, dims, channels, height):
        return node("Conv", [source, weight(key + "_w", dims)], key, [1, channels, height, height],
                    kernel_shape=[3, 3], pads=[1, 1, 1, 1])

    def reshape(source, key, dims):
        shape = tensor(key + "_shape", [len(dims)], Data_Type="int64", Data_Format="Offline", Data_Value=dims)
        return node("Reshape", [source, shape], key, dims)

    def attention(q, k, v, out):
        kt = node("Transpose", [k], "kt", [1, 2, 4, 4], perm=[0, 1, 3, 2])
        scores = node("MatMul", [q, kt], "scores", [1, 2, 4, 4])
        factor = tensor("scale", [1], Data_Format="Offline", Data_Value=0.5)
        scaled = node("Mul", [scores, factor], "scaled", [1, 2, 4, 4])
        probs = node("Softmax", [scaled], "probs", [1, 2, 4, 4], axis=-1)
        return node("MatMul", [probs, v], out, [1, 2, 4, 4])

    def feed_forward(source, bias=False):
        hidden = node("MatMul", [source, weight("ffn_up", [8, 16])], "hidden", [1, 4, 16])
        if bias:
            hidden = node("Add", [hidden, weight("ffn_b1", [16])], "hidden_bias", [1, 4, 16])
        active = node("Relu", [hidden], "active", [1, 4, 16])
        projected = node("MatMul", [active, weight("ffn_down", [16, 8])], "ffn_out", [1, 4, 8])
        if bias:
            projected = node("Add", [projected, weight("ffn_b2", [8])], "ffn_bias", [1, 4, 8])
        node("Add", [projected, source], "Y", [1, 4, 8])

    if name == "cnn":
        x = input_("X", [1, 3, 16, 16])
        c1 = conv(x, "c1", [4, 3, 3, 3], 4, 16)
        a1 = node("Relu", [c1], "a1", [1, 4, 16, 16])
        pool = node("MaxPool", [a1], "pool", [1, 4, 8, 8], kernel_shape=[2, 2], strides=[2, 2])
        c2 = conv(pool, "c2", [8, 4, 3, 3], 8, 8)
        a2 = node("Relu", [c2], "a2", [1, 8, 8, 8])
        gap = node("GlobalAveragePool", [a2], "gap", [1, 8, 1, 1])
        flat = node("Flatten", [gap], "flat", [1, 8], axis=1)
        node("Gemm", [flat, weight("fc", [8, 5])], "Y", [1, 5])
    elif name == "residual_cnn":
        x = input_("X", [1, 4, 8, 8])
        c1 = conv(x, "c1", [4, 4, 3, 3], 4, 8)
        a1 = node("Relu", [c1], "a1", [1, 4, 8, 8])
        c2 = conv(a1, "c2", [4, 4, 3, 3], 4, 8)
        residual = node("Add", [c2, x], "residual", [1, 4, 8, 8])
        node("Relu", [residual], "Y", [1, 4, 8, 8])
    elif name == "mha":
        q, k, v = [input_(key, [1, 2, 4, 4]) for key in ("Q", "K", "V")]
        attention(q, k, v, "Y")
    elif name == "ffn":
        feed_forward(input_("X", [1, 4, 8]), bias=True)
    elif name == "transformer":
        x = input_("X", [1, 4, 8])
        heads = []
        for key in ("query", "key", "value"):
            project = node("MatMul", [x, weight(key + "_w", [8, 8])], key, [1, 4, 8])
            split = reshape(project, key + "_split", [1, 4, 2, 4])
            heads.append(node("Transpose", [split], key + "_heads", [1, 2, 4, 4], perm=[0, 2, 1, 3]))
        ctx = attention(*heads, "context")
        transpose = node("Transpose", [ctx], "context_transposed", [1, 4, 2, 4], perm=[0, 2, 1, 3])
        merged = reshape(transpose, "merged", [1, 4, 8])
        projection = node("MatMul", [merged, weight("output_w", [8, 8])], "attention_out", [1, 4, 8])
        residual = node("Add", [x, projection], "attention_residual", [1, 4, 8])
        feed_forward(residual)
    else:
        raise KeyError(name)
    return {"Case_Name": name, "Case_Purpose": SCENARIOS[name], "Opset": 13, "Framework": "onnx",
            "Model_Inputs": model_inputs, "Model_Outputs": ["Y"], "Nodes": nodes}
