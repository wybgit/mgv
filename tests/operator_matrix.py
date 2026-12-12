"""Small opset-13 operator models and independent NumPy references."""

from itertools import product

import numpy as np


def _tensor(name, shape, dtype="float32", **fields):
    return {"Name": name, "Shape": ",".join(map(str, shape)), "Data_Type": dtype, **fields}


def _input(name, values):
    # Keep deterministic data on the real runtime input, not in an initializer.
    return _tensor(name, values.shape, Data_Format="Online", Data_Value=values.ravel().tolist())


def _const(name, values):
    return _tensor(name, values.shape, str(values.dtype), Data_Format="Offline",
                   Data_Value=values.ravel().tolist())


def _node(op, inputs, outputs, **attrs):
    return {"Node_Name": op, "Op_Type": op, "Inputs": inputs, "Outputs": outputs, "Attributes": attrs}


def _case(name, inputs, nodes, expected):
    return {
        "Case_Name": name, "Case_Purpose": f"独立参考校验 {name}", "Framework": "onnx",
        "Opset": 13, "Model_Inputs": inputs, "Model_Outputs": nodes[-1]["Outputs"], "Nodes": nodes,
    }, expected


def _single(name, op, inputs, extra, expected, **attrs):
    outputs = [_tensor(key, value.shape, str(value.dtype)) for key, value in expected.items()]
    return _case(name, inputs, [_node(op, inputs + extra, outputs, **attrs)], expected)


CONV_VARIANTS = tuple(product((1, 3), (1, 2), (1, 2, 4), (False, True)))
TOPK_VARIANTS = tuple(product((-1, 1), (False, True), (0, 1), (0, 1)))


def conv_case(kernel, stride, group, asymmetric):
    x = (np.arange(384, dtype=np.float32).reshape(1, 4, 8, 12) % 13 - 6) / 8
    weights = (np.arange(4 * (4 // group) * kernel**2, dtype=np.float32)
               .reshape(4, 4 // group, kernel, kernel) % 7 - 3) / 4
    pads = [0, 1, 1, 0] if asymmetric else [0] * 4
    padded = np.pad(x, ((0, 0), (0, 0), (pads[0], pads[2]), (pads[1], pads[3])))
    height, width = [(side - kernel) // stride + 1 for side in padded.shape[-2:]]
    result = np.empty((1, 4, height, width), dtype=np.float32)
    channels = 4 // group
    for channel, row, col in product(range(4), range(height), range(width)):
        start = (channel // channels) * channels
        h, w = row * stride, col * stride
        patch = padded[0, start:start + channels, h:h + kernel, w:w + kernel]
        result[0, channel, row, col] = np.sum(patch * weights[channel])
    return _single(f"conv-k{kernel}-s{stride}-g{group}-pad{int(asymmetric)}", "Conv",
                   [_input("X", x)], [_const("W", weights)], {"Y": result},
                   kernel_shape=[kernel, kernel], strides=[stride, stride], group=group, pads=pads)


def topk_case(axis, full_k, largest, ordered):
    x = np.array([[[5, 5, 1, 1], [9, 9, 3, 3]]], dtype=np.float32)
    k = x.shape[axis] if full_k else 1
    indices = np.take(np.argsort(-x if largest else x, axis=axis, kind="stable"), range(k), axis=axis)
    values = np.take_along_axis(x, indices, axis=axis)
    return _single(f"topk-axis{axis}-k{k}-largest{largest}-sorted{ordered}", "TopK",
                   [_input("X", x)], [_const("K", np.array([k], dtype=np.int64))],
                   {"Values": values, "Indices": indices}, axis=axis, largest=largest, sorted=ordered)


COMMON = (
    "add-broadcast", "sub-cross-rank", "mul-channelwise", "averagepool-count-pad",
    "maxpool-rectangular", "pad-asymmetric", "resize-nearest-floor", "resize-nearest-ceil",
    "matmul-batched", "gemm-transposed-bias", "softmax-last-axis", "reducesum-negative-axes",
    "gather-repeated", "concat-negative-axis", "transpose-nhwc",
)

PLATFORM_SAMPLE = (
    "add-broadcast", "averagepool-count-pad", "pad-asymmetric", "resize-nearest-ceil",
    "matmul-batched", "softmax-last-axis", "gather-repeated",
)


def common_case(name):
    x = np.arange(24, dtype=np.float32).reshape(1, 2, 3, 4) / 8
    x_input = _input("X", x)
    operand = np.array([0.25, 0.75], dtype=np.float32).reshape(1, 2, 1, 1)
    if name == "add-broadcast":
        return _single(name, "Add", [x_input, _input("B", operand)], [], {"Y": x + operand})
    if name == "sub-cross-rank":
        b = np.array([0.25, 0.75, -0.5, 0.5], dtype=np.float32)
        return _single(name, "Sub", [x_input, _input("B", b)], [], {"Y": x - b})
    if name == "mul-channelwise":
        return _single(name, "Mul", [x_input], [_const("B", operand)], {"Y": x * operand})
    if name in ("averagepool-count-pad", "maxpool-rectangular"):
        if name == "maxpool-rectangular":
            patches = np.lib.stride_tricks.sliding_window_view(x, (2, 3), axis=(-2, -1))
            return _single(name, "MaxPool", [x_input], [], {"Y": patches.max(axis=(-2, -1))},
                           kernel_shape=[2, 3])
        padded = np.pad(x, ((0, 0), (0, 0), (1, 0), (0, 1)))
        patches = np.lib.stride_tricks.sliding_window_view(padded, (2, 2), axis=(-2, -1))
        return _single(name, "AveragePool", [x_input], [], {"Y": patches.mean(axis=(-2, -1))},
                       kernel_shape=[2, 2], pads=[1, 0, 0, 1], count_include_pad=1)
    if name == "pad-asymmetric":
        pads = np.array([0, 0, 1, 0, 0, 0, 0, 2], dtype=np.int64)
        y = np.pad(x, ((0, 0), (0, 0), (1, 0), (0, 2)))
        return _single(name, "Pad", [x_input], [_const("Pads", pads)], {"Y": y}, mode="constant")
    if name.startswith("resize-nearest-"):
        mode = name.rsplit("-", 1)[-1]
        rounding = np.floor if mode == "floor" else np.ceil
        h = np.clip(rounding(np.arange(6) / 2).astype(int), 0, 2)
        w = np.clip(rounding(np.arange(6) / 1.5).astype(int), 0, 3)
        y = np.take(np.take(x, h, axis=2), w, axis=3)
        roi = np.array([0, 0, 0, 0, 1, 1, 1, 1], dtype=np.float32)
        scales = np.array([1, 1, 2, 1.5], dtype=np.float32)
        return _single(name, "Resize", [x_input], [_const("ROI", roi), _const("Scales", scales)], {"Y": y},
                       mode="nearest", nearest_mode=mode, coordinate_transformation_mode="asymmetric")
    if name == "matmul-batched":
        b = (np.arange(12, dtype=np.float32).reshape(4, 3) - 5) / 16
        return _single(name, "MatMul", [x_input], [_const("B", b)], {"Y": x @ b})
    if name == "gemm-transposed-bias":
        a = x.reshape(6, 4)
        b = (np.arange(12, dtype=np.float32).reshape(3, 4) - 5) / 16
        bias = np.array([0.25, 0.5, -0.25], dtype=np.float32)
        return _single(name, "Gemm", [_input("X", a)], [_const("B", b), _const("Bias", bias)],
                       {"Y": a @ b.T + bias}, transB=1)
    if name == "softmax-last-axis":
        exponent = np.exp(x - np.max(x, axis=-1, keepdims=True))
        return _single(name, "Softmax", [x_input], [], {"Y": exponent / exponent.sum(axis=-1, keepdims=True)},
                       axis=-1)
    if name == "reducesum-negative-axes":
        return _single(name, "ReduceSum", [x_input], [_const("Axes", np.array([-1, 1], dtype=np.int64))],
                       {"Y": x.sum(axis=(-1, 1), keepdims=True)}, keepdims=1)
    if name == "gather-repeated":
        indices = np.array([3, 0, 3], dtype=np.int64)
        return _single(name, "Gather", [x_input], [_const("Idx", indices)],
                       {"Y": np.take(x, indices, axis=-1)}, axis=-1)
    if name == "concat-negative-axis":
        b = np.full((1, 2, 3, 1), 0.25, dtype=np.float32)
        return _single(name, "Concat", [x_input, _input("B", b)], [],
                       {"Y": np.concatenate((x, b), axis=-1)}, axis=-1)
    if name == "transpose-nhwc":
        return _single(name, "Transpose", [x_input], [], {"Y": x.transpose(0, 2, 3, 1)}, perm=[0, 2, 3, 1])
    raise KeyError(name)
