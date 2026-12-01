"""Deterministic responses for API and browser regression tests."""
import json

from tests.test_units import GOOD_IR


class RegressionLLM:
    async def chat(self, messages, on_delta=None, **_):
        role = messages[0]["content"]
        if "测试用例规划师" in role:
            reply = {"cases": [{"name": "conv", "intent": "验证 Conv", "task": "卷积",
                                "rebuild_prompt": "基础 Conv 模型"}]}
        elif "评审 NPU 用例计划覆盖" in role:
            reply = {"summary": "覆盖已核对", "covered": ["卷积"], "gaps": [], "suggestions": []}
        elif "NPU 验证结果分析师" in role:
            reply = {"category": "pass", "conclusion": "执行证据已核对", "advice": ""}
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
