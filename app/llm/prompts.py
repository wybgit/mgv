"""四角色提示词：planner 拆解 / generator 生成 / repair 修复 / analyst 归因。"""

from __future__ import annotations

from .oplist import OPERATOR_REF

DSL_SPEC = """IR JSON DSL 规范（严格遵守，字段名区分大小写）：
{
  "Case_Name": "简洁英文标识",
  "Case_Purpose": "中文一句话目的"
  "Framework": "onnx",
  "Opset": 13,
  "Model_Inputs": ["X"] 或 [{"Name": "X", "Shape": "1,3,64,64", "Data_Type": "float32"}]（两种形式均可，字符串名字列表更简洁）,
  "Model_Outputs": ["Y"] 或 [{"Name": "Y", "Shape": "1,8,64,64", "Data_Type": "float32"}],
  "Nodes": [
    {
      "Node_Name": "conv1",
      "Op_Type": "Conv",
      "Inputs": [
        {"Name": "X", "Shape": "1,3,64,64", "Data_Type": "float32",
         "Data_Format": "Online", "Data_Range": [0, 1]},
        {"Name": "W", "Shape": "8,3,3,3", "Data_Type": "float32",
         "Data_Format": "Offline", "Data_Range": [-0.1, 0.1]}
      ],
      "Outputs": [
        {"Name": "conv1_out", "Shape": "1,8,64,64", "Data_Type": "float32"}
      ],
      "Attributes": [
        {"Name": "kernel_shape", "Type": "INTS", "Value": [3, 3]},
        {"Name": "strides", "Type": "INTS", "Value": [1, 1]},
        {"Name": "pads", "Type": "INTS", "Value": [1, 1, 1, 1]}
      ]
    }
  ]
}
硬性规则：
1. 模型输入张量 Data_Format 必须是 "Online"（在线数据，由工具采样）；权重/常量必须是 "Offline"（工具按 Data_Range 随机或 Data_Value 精确生成）
2. 级联节点：后一节点输入名 = 前一节点输出名，且 Data_Format 恢复 Online
3. 输出张量不设置 Data_Format/Data_Range
4. Shape 是逗号分隔整数字符串（不带方括号），Conv/MatMul 输入输出必须与算子语义精确匹配（工具会逐节点形状推断校验，矛盾直接打回）
5. 只允许白名单算子（见下），算子名按 ONNX 规范大小写
6. Attributes 用算子的 ONNX 标准属性名与合法值
7. 数值范围建议：权重 [-0.1, 0.1]，偏置 [0, 0.01]，输入 [0, 1]，避免 inf/nan
8. 单输出模型（Model_Outputs 长度 1）——当前精度比对仅支持首输出"""

ATC_KNOWLEDGE = """ATC/Hi3519DV500 领域知识（生成测试用例时参考）：
- 量化：默认 A8W8（int8 激活×int8 权重），校准数据 float32 NCHW 连续裸数据
- 中间数据布局为 5D NC1HWC0（C0=8），C1Pitch 8 字节对齐；非对齐 shape 更容易暴露缺陷
- 融合行为：Conv+BN 折叠进权重、Conv+Relu 融合、层间 M2M/深度融合对小图敏感（32~56 小图 M2M，112+ 融合）
- 通道数非 8/16 对齐（如 3、17）、kernel 1x1/5x5/7x7、stride 2、dilation 2、pad 0/非对称都是高价值变异点
- MatMul/Conv 大维度、边界 shape（1x1、全 1 通道、单元素张量）值得覆盖"""


def planner_prompt(user_prompt: str, max_cases: int = 8) -> list[dict]:
    return [
        {"role": "system", "content": (
            "你是 NPU 编译器测试用例规划师。先拆成可验证的子任务，再为各子任务设计独立测试用例。相同验证目标下的参数变体使用相同 task 标题。"
            "拆解原则：一个用例 = 一个独立可验证的算子/结构组合；"
            "描述中的枚举/区间语义（如『输入遍历 1 到 3 路』）要逐档拆开、端点不省略；"
            "单模型需求返回 1 项。只输出 JSON，不要解释。"
            "格式：{\"cases\": [{\"task\": \"中文子任务标题\", \"name\": \"英文短标识\", \"intent\": \"中文一句话验证意图\", "
            "\"rebuild_prompt\": \"给生成器的完整中文描述，含算子/形状/类型/数值范围\"}]}")},
        {"role": "user", "content": f"用户需求：{user_prompt}\n最多拆 {max_cases} 个用例。"},
    ]


def generator_prompt(rebuild_prompt: str, repair_hint: str | None = None) -> list[dict]:
    spec = DSL_SPEC + "\n\n可用算子白名单及最小属性要求：\n" + OPERATOR_REF
    msgs = [
        {"role": "system", "content": (
            "你是 ONNX 测试用例生成器。按描述生成单个测试用例的 IR JSON。"
            "只输出一个 JSON 对象（不要 markdown 围栏、不要解释）。\n" + spec)},
        {"role": "user", "content": f"生成测试用例：{rebuild_prompt}"},
    ]
    if repair_hint:
        msgs.append({"role": "system", "content": (
            "你上一版生成物校验失败，错误信息如下，请修复后重新输出完整 JSON"
            f"（保持原意图不变）：\n{repair_hint}")})
    return msgs


def analyst_prompt(job_prompt: str, case_reports: str) -> list[dict]:
    return [
        {"role": "system", "content": (
            "你是 NPU 编译器测试结论分析师。根据任务的全部用例验证数据输出综合结论。"
            + ATC_KNOWLEDGE +
            "\n只输出 JSON：{\"category\": \"pass|accuracy_issue|tool_suspected_defect|"
            "generator_issue|mixed\", \"conclusion\": \"一句话中文结论\", "
            "\"advice\": \"中文建议（失败场景必须给出归因方向）\"}。")},
        {"role": "user", "content": f"任务描述：{job_prompt}\n\n各用例验证数据：\n{case_reports}"},
    ]
