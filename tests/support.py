"""Deterministic responses for API and browser regression tests."""
import json

from tests.test_units import GOOD_IR


class RegressionLLM:
    async def chat(self, messages, on_delta=None, **_):
        role = messages[0]["content"]
        if "ATC 测试知识库匹配器" in role:
            context = json.loads(messages[-1]["content"])
            reply = {"matches": [{"id": item["id"], "points": [1]} for item in context["catalog"]
                                 if item["name"] == "回归自定义场景"]}
        elif "判断测试复杂度" in role:
            reply = {"complexity": "simple", "summary": "单算子"}
        elif "独立审核 Agent B" in role:
            reply = {"verdict": "accept", "summary": "复核通过"}
        elif "根据本版审核" in role:
            reply = {"action": "accept", "summary": "采纳"}
        elif "你负责提出测试设计" in role:
            reply = {"cases": [{"name": "Conv", "intent": "验证 Conv", "rebuild_prompt": "基础 Conv 模型",
                     "contract": {"opset": 13,
                     "inputs": [{"name": "X", "shape": [1,3,8,8], "dtype": "FLOAT"}],
                     "initializers": [{"name": "W", "shape": [4,3,3,3], "dtype": "FLOAT"},
                                      {"name": "B", "shape": [4], "dtype": "FLOAT"}],
                     "outputs": [{"name": "Y", "shape": [1,4,8,8], "dtype": "FLOAT"}],
                     "nodes": [{"op": "Conv", "inputs": ["X","W","B"], "outputs": ["Y"],
                                "attrs": {"pads": [1,1,1,1], "strides": [1,1]}}]}}]}
        elif "测试用例规划师" in role:
            reply = {"cases": [{"name": "conv", "intent": "验证 Conv", "task": "卷积",
                                "rebuild_prompt": "基础 Conv 模型"}]}
        elif "ATC 验证意图提取器" in role:
            if "8×12" in messages[-1]["content"]:
                reply = {"sweep": {
                    "resolutions": [[8, 12], [12, 16]], "input_channels": [2], "output_channels": [2],
                    "kernel_sizes": [1], "strides": [1], "dilations": [1], "groups": [1],
                    "paddings": ["same"],
                }, "clarifications": []}
            else:
                reply = {"sweep": None, "clarifications": ["请确认输入尺寸。"]}
        elif "评审 NPU 用例计划覆盖" in role:
            reply = {"summary": "覆盖已核对", "covered": ["卷积"], "gaps": [], "suggestions": []}
        elif "NPU 单用例结果分析师" in role:
            reply = {"conclusion": "单用例证据已核对", "next_check": ""}
        elif "mgv 工程分析" in role:
            reply = {"conclusion": "工程证据已核对", "priorities": []}
        elif "NPU 验证结果分析师" in role:
            reply = {"category": "pass", "conclusion": "执行证据已核对", "advice": ""}
            failed = [line.split()[1] for line in messages[1]["content"].splitlines()
                      if line.startswith("## ") and "(status=failed," in line]
            if failed:
                reply.update(category="accuracy_issue", findings=[{
                    "case_ids": failed, "stage": "compare", "cause": "精度比对失败", "confidence": "suspected",
                    "evidence_ids": [], "next_check": "核对报告与判定规则",
                }])
        elif "已有用例设计增量用例" in role:
            context = json.loads(messages[-1]["content"])
            scenario = context["scenarios"][-1]["name"] if context["scenarios"] else ""
            reply = {"cases": [{"name": "extra", "task": "卷积补充", "intent": "增加合法边界",
                                "gap": "补测边界", "scenario": scenario,
                                "rebuild_prompt": "补充一个不同形状的 Conv"}]}
        else:
            reply = GOOD_IR
        text = json.dumps(reply, ensure_ascii=False)
        if on_delta:
            on_delta("thought", "回归测试的思考日志")
            on_delta("answer", text)
        return text
