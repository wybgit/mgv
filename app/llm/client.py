"""OpenAI 兼容 LLM 客户端：SSE 流式，thought(reasoning_content)/answer(content) 双流。"""

from __future__ import annotations

import json
from typing import Callable

import httpx

from ..config import load_settings, load_api_key


class LLMError(Exception):
    pass


class LLMClient:
    async def chat(self, messages: list[dict], on_delta: Callable[[str, str], None] | None = None,
                   temperature: float | None = None) -> str:
        s = load_settings()["llm"]
        key = load_api_key()
        if not key:
            raise LLMError("API key 未配置")
        body = {
            "model": s.get("model", "intern-latest"),
            "messages": messages,
            "stream": True,
            "max_tokens": s.get("max_tokens", 8192),
            "temperature": s.get("temperature", 0.7) if temperature is None else temperature,
            "top_p": s.get("top_p", 0.9),
        }
        url = s.get("base_url", "").rstrip("/") + "/chat/completions"
        answer_parts: list[str] = []
        try:
            async with httpx.AsyncClient(timeout=s.get("timeout_s", 600)) as client:
                async with client.stream("POST", url, json=body,
                                         headers={"Authorization": f"Bearer {key}"}) as resp:
                    if resp.status_code != 200:
                        text = await resp.aread()
                        raise LLMError(f"HTTP {resp.status_code}: {text.decode('utf-8', 'replace')[:300]}")
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}
                        thought = delta.get("reasoning_content") or delta.get("reasoning")
                        if thought and on_delta:
                            on_delta("thought", thought)
                        content = delta.get("content")
                        if content:
                            answer_parts.append(content)
                            if on_delta:
                                on_delta("answer", content)
        except httpx.HTTPError as e:
            raise LLMError(f"网络错误: {e}") from e
        return "".join(answer_parts)
