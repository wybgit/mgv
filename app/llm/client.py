"""OpenAI 兼容 LLM 客户端：SSE 流式，thought(reasoning_content)/answer(content) 双流。"""

from __future__ import annotations

import json
from typing import Callable
from urllib.parse import urlsplit

import httpx

from ..config import load_settings, load_api_key


class LLMError(Exception):
    def __init__(self, message: str, *, retryable: bool = True, partial: str = ""):
        super().__init__(message)
        self.retryable = retryable
        self.partial = partial


class LLMClient:
    async def chat(self, messages: list[dict], on_delta: Callable[[str, str], None] | None = None,
                   temperature: float | None = None, *, structured: bool = False) -> str:
        s = load_settings()["llm"]
        key = load_api_key()
        if not key:
            raise LLMError("LLM API key 未配置", retryable=False)
        body = {
            "model": s.get("model", "intern-latest"),
            "messages": messages,
            "stream": True,
            "max_tokens": s.get("max_tokens", 8192),
            "temperature": s.get("temperature", 0.7) if temperature is None else temperature,
            "top_p": s.get("top_p", 0.9),
        }
        url = s.get("base_url", "").rstrip("/") + "/chat/completions"
        # The hosted Intern endpoint uses a provider-specific request field.
        # Leave other OpenAI-compatible endpoints and non-structured chat alone.
        if structured and urlsplit(url).hostname == "chat.intern-ai.org.cn":
            body["thinking_mode"] = False
        answer_parts: list[str] = []
        finish_reason = None
        saw_reasoning = False
        done = False
        try:
            async with httpx.AsyncClient(timeout=s.get("timeout_s", 600)) as client:
                async with client.stream("POST", url, json=body,
                                         headers={"Authorization": f"Bearer {key}"}) as resp:
                    if resp.status_code != 200:
                        text = await resp.aread()
                        raise LLMError(
                            f"LLM HTTP {resp.status_code}: {text.decode('utf-8', 'replace')[:300]}",
                            retryable=resp.status_code == 429 or resp.status_code >= 500)
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            done = True
                            break
                        try:
                            chunk = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(chunk, dict):
                            continue
                        if chunk.get("error"):
                            error = chunk["error"]
                            message = error.get("message", "") if isinstance(error, dict) else str(error)
                            raise LLMError(f"LLM 流返回错误：{message[:250]}", partial="".join(answer_parts))
                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        choice = choices[0]
                        finish_reason = choice.get("finish_reason") or finish_reason
                        delta = choice.get("delta") or {}
                        thought = delta.get("reasoning_content") or delta.get("reasoning")
                        if isinstance(thought, str) and thought:
                            saw_reasoning = True
                            if on_delta:
                                on_delta("thought", thought)
                        content = delta.get("content")
                        if isinstance(content, str) and content:
                            answer_parts.append(content)
                            if on_delta:
                                on_delta("answer", content)
        except httpx.HTTPError as e:
            raise LLMError(f"LLM 网络错误: {e}", partial="".join(answer_parts)) from e
        answer = "".join(answer_parts)
        if finish_reason == "length":
            raise LLMError(f"LLM 输出达到长度上限（max_tokens={body['max_tokens']}）",
                           partial=answer)
        if finish_reason == "content_filter":
            raise LLMError("LLM 输出被服务端过滤", retryable=False, partial=answer)
        if not answer.strip():
            message = "LLM 仅返回思考内容，未返回正式输出" if saw_reasoning else "LLM 未返回正式输出"
            raise LLMError(message)
        if not done and not finish_reason:
            raise LLMError("LLM 流提前结束，输出可能不完整", partial=answer)
        return answer
