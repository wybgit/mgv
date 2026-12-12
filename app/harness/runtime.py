"""Per-job text-only agent runtime. Only the harness executes validation tools."""
import asyncio
import json
import os
import signal
import tempfile
from urllib.parse import urlsplit

from ..llm.client import LLMError


def runtime(manager, job):
    if job is None:
        return manager.llm
    backend = job.options.get("agent_backend", "configured")
    if job.options.get("mode") != "full_auto" or backend == "configured":
        return manager.llm
    return CommandClient(backend)


class CommandClient:
    def __init__(self, backend):
        if backend not in ("opencode", "claude"):
            raise ValueError("未知 Agent 后端")
        self.backend = backend

    async def chat(self, messages, on_delta=None, **kwargs):
        env = os.environ.copy()
        if self.backend == "claude":
            args = [env.get("MGV_CLAUDE_BIN", "claude"), "-p", "--no-session-persistence",
                    "--tools", "", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
                    "--disable-slash-commands", "--output-format", "json"]
        else:
            args = [env.get("MGV_OPENCODE_BIN", "opencode"), "run", "--pure", "--format", "json"]
            if env.get("MGV_OPENCODE_MODEL"):
                args.extend(["--model", env["MGV_OPENCODE_MODEL"]])
            env["OPENCODE_CONFIG_CONTENT"] = '{"permission":{"*":"deny"},"share":"disabled"}'
        prompt = "只根据以下消息返回一个 JSON 对象，禁止工具调用。\n" + json.dumps(messages, ensure_ascii=False)
        with tempfile.TemporaryDirectory(prefix="mgv-agent-") as cwd:
            if self.backend == "opencode" and not env.get("MGV_OPENCODE_MODEL"):
                # Default to the same trusted endpoint as the web service. Keep sessions ephemeral.
                from ..config import load_api_key, load_settings
                settings = load_settings()["llm"]
                model = settings["model"]
                conf = json.loads(env["OPENCODE_CONFIG_CONTENT"])
                model_options = {}
                if urlsplit(settings["base_url"]).hostname == "chat.intern-ai.org.cn":
                    model_options["thinking_mode"] = False
                conf.update(enabled_providers=["mgv"], provider={"mgv": {
                    "npm": "@ai-sdk/openai-compatible", "name": "MGV",
                    "options": {"baseURL": settings["base_url"].rstrip("/"),
                                "apiKey": "{env:MGV_RUNTIME_TOKEN}"},
                    "models": {model: {"name": model, "options": model_options}},
                }})
                env.update(MGV_RUNTIME_TOKEN=load_api_key() or "", OPENCODE_CONFIG_CONTENT=json.dumps(conf),
                           XDG_CONFIG_HOME=cwd, XDG_DATA_HOME=cwd, OPENCODE_DISABLE_MODELS_FETCH="true")
                args.extend(["--model", "mgv/" + model])
            try:
                process = await asyncio.create_subprocess_exec(
                    *args, cwd=cwd, env=env, start_new_session=True,
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL)
            except OSError as exc:
                raise LLMError(f"无法启动 {self.backend}，请检查服务端 CLI 路径", retryable=False) from exc
            try:
                raw, _ = await asyncio.wait_for(process.communicate(prompt.encode()), 180)
            except asyncio.TimeoutError as exc:
                raise LLMError(f"{self.backend} 请求超时") from exc
            finally:
                if process.returncode is None:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    await process.wait()
        try:
            if process.returncode:
                raise ValueError()
            if self.backend == "claude":
                reply = json.loads(raw)
                answer = None if reply.get("is_error") else reply.get("result")
            else:
                events = [json.loads(line) for line in raw.splitlines() if line.strip()]
                if any(e.get("type") in ("error", "tool_use") for e in events):
                    raise ValueError()
                answer = "".join(e["part"]["text"] for e in events if e.get("type") == "text")
            if not isinstance(answer, str) or not answer.strip():
                raise ValueError()
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise LLMError(f"{self.backend} 未返回有效文本，请检查 CLI 登录、模型及连接") from exc
        if on_delta:
            on_delta("answer", answer)
        return answer
