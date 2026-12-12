from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from app.harness.prompt import intent_messages
from app.llm.client import LLMClient, LLMError
from app.llm.prompts import analyst_prompt

FIXTURES = json.loads((HERE / "fixtures.json").read_text(encoding="utf-8"))


def fixture(prompt, options, context):
    case_id = context["vars"]["case_id"]
    return {"output": json.dumps(FIXTURES[case_id], ensure_ascii=False)}


def analysis_fixture(prompt, options, context):
    variables = context["vars"]
    audit = variables["audit"]
    finding = {**variables["fixture"], "case_ids": audit["case_ids"],
               "evidence_ids": [item["id"] for item in audit["evidence"]]}
    verdict = {"category": variables["expected"].get("category", "mixed"),
               "conclusion": finding["cause"], "advice": finding["next_check"], "findings": [finding]}
    return {"output": json.dumps(verdict, ensure_ascii=False)}


def analysis_live(prompt, options, context):
    if os.environ.get("MGV_PROMPTFOO_LIVE") != "1":
        return {"error": "Set MGV_PROMPTFOO_LIVE=1 to evaluate against the configured mgv LLM."}

    async def complete():
        messages = analyst_prompt(prompt, context["vars"]["reports"])
        return await asyncio.wait_for(LLMClient().chat(messages, structured=True, temperature=0.1), timeout=120)

    try:
        return {"output": asyncio.run(complete())}
    except (LLMError, asyncio.TimeoutError):
        return {"error": "Configured mgv LLM did not complete the analysis."}


async def _complete(description, revision, variables):
    messages = intent_messages(variables.get("original_description", description), revision=revision,
                               activation=variables.get("activation"))
    if variables.get("original_description"):
        messages.extend([
            {"role": "assistant", "content": json.dumps({"sweep": None, "clarifications": [variables["prior_question"]]},
                                                      ensure_ascii=False)},
            {"role": "user", "content": description},
        ])
    return await asyncio.wait_for(
        LLMClient().chat(messages, structured=True, temperature=0.1),
        timeout=120,
    )


def live(prompt, options, context):
    if os.environ.get("MGV_PROMPTFOO_LIVE") != "1":
        return {"error": "Set MGV_PROMPTFOO_LIVE=1 to evaluate against the configured mgv LLM."}
    revision = options["config"]["revision"]
    try:
        return {"output": asyncio.run(_complete(prompt, revision, context["vars"]))}
    except asyncio.TimeoutError:
        return {"error": "Configured mgv LLM did not respond within 120 seconds."}
    except LLMError as exc:
        # Keep raw upstream response bodies, endpoint details, and credentials out of eval reports.
        http = re.search(r"HTTP (\d{3})", str(exc))
        if http:
            return {"error": f"Configured mgv LLM returned HTTP {http.group(1)}."}
        if "API key" in str(exc):
            return {"error": "The mgv LLM API key is not configured."}
        if "长度上限" in str(exc):
            return {"error": "Configured mgv LLM output reached its token limit."}
        return {"error": "Configured mgv LLM did not provide a complete response."}
