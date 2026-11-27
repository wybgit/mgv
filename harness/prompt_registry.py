"""Versioned prompt assets shared by the domain workflow and model generation."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).with_name("prompts")


def template(name, override=None):
    asset = json.loads((ROOT / (name + ".json")).read_text(encoding="utf-8"))
    system = asset["system"]
    if name == "model":
        examples = json.loads((ROOT / "model_examples.json").read_text(encoding="utf-8"))
        system += "\n已通过编解码严格检查的最小DSL示例（按测试目标选结构，不照抄形状）：\n" + json.dumps(examples, ensure_ascii=False)
    if override:
        if not isinstance(override, str) or len(override) > 20000:
            raise ValueError("模板覆盖需为不超过20000字符的文本")
        system += "\n本任务补充要求（不可覆盖JSON协议、安全边界和opset13）：\n" + override
    return system, {"template_id": asset["template_id"], "version": asset["version"], "sha256": hashlib.sha256(system.encode()).hexdigest(), "override": override or None}


def shape_feedback(ir):
    """Explain deterministic Conv dimensions; never change a generated graph."""
    result = []
    for node in (ir or {}).get("Nodes", []):
        if node.get("Op_Type", "").lower() != "conv":
            continue
        try:
            x, weight = node["Inputs"][:2]
            shape, kernel = x["Shape"], weight["Shape"][2:]
            attrs = {a["Name"].lower(): a["Value"] for a in node.get("Attributes", [])}
            n = len(kernel)
            pads, strides, dilation = attrs.get("pads", [0] * (2*n)), attrs.get("strides", [1]*n), attrs.get("dilations", [1]*n)
            if attrs.get("auto_pad", "NOTSET") not in ("NOTSET", ""):
                continue
            expected = [shape[0], weight["Shape"][0]] + [(shape[i+2] + pads[i] + pads[i+n] - dilation[i]*(kernel[i]-1) - 1)//strides[i] + 1 for i in range(n)]
            result.append({"node": node["Node_Name"], "field": "Outputs[0].Shape", "declared": node["Outputs"][0]["Shape"], "expected": expected, "formula": "floor((input+pad_begin+pad_end-dilation*(kernel-1)-1)/stride)+1", "instruction": "仅修正错误的生成声明与下游一致性；不得改变用户输入/卷积参数"})
        except (KeyError, TypeError, IndexError, ZeroDivisionError):
            continue
    return result


def operator_names(task):
    spec = task.get("model_spec") or {}
    nodes = spec.get("nodes", []) if isinstance(spec, dict) else []
    names = task.get("operators") or [n.get("op_type") or n.get("Op_Type") for n in nodes]
    names = [n for n in names if isinstance(n, str) and n]
    if not names:
        # Legacy cases only: tokenize complete words; kernel_size must not select Size.
        import re
        from .dsl import operator_catalog
        words = set(re.findall(r"[A-Za-z][A-Za-z0-9_]*", task.get("spec", "") + " " + task.get("title", "")))
        names = [s["name"] for s in operator_catalog() if s["name"].lower() in {w.lower() for w in words}]
    return list(dict.fromkeys(names))
