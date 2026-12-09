"""Convert a natural-language request into an executable Conv sweep plan."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from ..llm.jsonl import extract_json
from .spec import ConvSweep


class IntentPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sweep: ConvSweep | None
    clarifications: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]] = Field(max_length=8)

    @model_validator(mode="after")
    def _require_plan_or_questions(self):
        if (self.sweep is None) != bool(self.clarifications):
            raise ValueError("响应必须提供一份完整规格或至少一个待确认问题")
        return self


SCHEMA = """只输出 JSON 对象，顶层只有 sweep 和 clarifications。
成功示例：{"sweep":{"resolutions":[[224,224]],"input_channels":[1],"output_channels":[1],"kernel_sizes":[3],"strides":[1],"dilations":[1],"groups":[1],"paddings":["valid"]},"clarifications":[]}
需要澄清：{"sweep":null,"clarifications":["待用户确认的问题"]}
resolutions 中每项为 [H,W]。其余数值字段为正整数数组；paddings 只允许 valid、same。"""

BASELINE = """把请求转换为 FP32 NCHW 单节点 Conv 泛化规格。缺少非必填参数时使用示例默认值。
不明确的分辨率或超出单节点 FP32 Conv 的请求应先澄清。"""

CURRENT = """你是 mgv ATC 验证意图提取器。提取有限的 Conv 参数轴，Harness 随后生成合法组合。
按下面的顺序决策。只要需要确认就结束，返回 sweep=null 和非空 clarifications。只有通过所有检查才能返回完整的 sweep 和空数组 clarifications；禁止把可执行规格和问题放在同一个响应里。

1. 先检查分辨率是否完整、无歧义。每个用户要求的尺寸（包括区间的两个端点）都必须由用户明确给定 H 和 W，或给出 UHD / DCI 定义。
   - 未给任何分辨率（即使已指定通道、卷积核等参数），必须返回 {"sweep":null,"clarifications":["请提供要测试的输入分辨率（高×宽），可以列出多个尺寸。"]}。
   - 裸写 4K 而未给对应的尺寸或 UHD / DCI 定义时，即使另一个端点已给出，也必须返回 {"sweep":null,"clarifications":["4K 指 UHD（高2160×宽3840）还是 DCI（高2160×宽4096）？"]}。不要替用户选择，也不要把两种解释作为两个测试尺寸。
   - 明确指定 UHD 或 DCI 时，分别用 [2160,3840] 或 [2160,4096]。若用户明确写的是宽×高，转换成 [高,宽]。尺寸成对，保留矩形、所有明确尺寸和区间端点；只给区间时不添加未指定的中间分辨率。
   - 下方 JSON 的成功示例只说明格式；其中 224×224 永远不是分辨率默认值。实际规格的每对像素尺寸必须能追溯到用户请求，不能从示例复制。

2. 检查请求能否用当前规格表达。仅支持 ONNX opset 13、FP32、N=1、NCHW 的单输入单输出 2D Conv，权重随机采样，无偏置。明确请求其他算子、拓扑、数据类型、布局、批大小或固定权重时，返回 sweep=null，说明范围并询问如何调整。kernel 仅接受正方形单边长；stride、dilation 是两轴相同的整数。padding=0、无填充为 valid；same 使用 ONNX SAME_UPPER。不支持的非对称核、任意数值填充、相关组合条件，或全部组合明显非法（如 group 不能整除输入或输出通道）时，先询问可接受的参数。

3. 在完整的 sweep 中，按不同字段保留用户指定的输入通道、输出通道和每个参数枚举。仅对未提及的非分辨率参数使用默认值：输入和输出通道各 [1]，kernel_sizes 为 [3]，strides、dilations 和 groups 各 [1]，paddings 为 ["valid"]。clarifications 必须是空数组。"""


def intent_messages(description: str, revision: Literal["baseline", "current"] = "current",
                    *, activation: Literal["Relu"] | None = None) -> list[dict[str, str]]:
    """Prompt revisions share the same response contract for Promptfoo comparisons."""
    variants = {"baseline": BASELINE, "current": CURRENT}
    if revision not in variants:
        raise ValueError(f"未知意图提示词版本：{revision}")
    if not description.strip():
        raise ValueError("测试描述不能为空")
    system = variants[revision] + "\n" + SCHEMA
    if activation == "Relu":
        system += ("\n用户在页面已明确选择固定拓扑 Conv → Relu。"
                   "当前规格只需提取 Conv 参数，尾部 Relu 由 Harness 追加。"
                   "用户描述与这个固定拓扑冲突时需要澄清。")
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": description.strip()},
    ]


def parse_intent(response: str) -> IntentPlan:
    return IntentPlan.model_validate(extract_json(response))
