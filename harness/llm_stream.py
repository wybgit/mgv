"""Provider stream decoding and durable, replayable public output events."""
import json
import threading
from pathlib import Path

_lock = threading.RLock()


class ProviderOutputError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(code + ": " + message)


def append_event(root, event):
    root = Path(root)
    with _lock:
        path = root / "events.jsonl"
        root.mkdir(parents=True, exist_ok=True)
        rows = read_events(root, 0)
        row = {**event, "seq": rows[-1]["seq"] + 1 if rows else 1}
        with path.open("a", encoding="utf-8") as out:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row


def read_events(root, after=0):
    path = Path(root) / "events.jsonl"
    with _lock:
        if not path.exists():
            return []
        rows = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue  # interrupted final write is not a completed event
            if row["seq"] > after:
                rows.append(row)
        return rows


def decode_sse(response, protocol, emit):
    """Consume actual provider chunks. Never manufacture deltas from final text."""
    content, reasoning = [], []
    metadata = {"finish_reason": None, "model": None, "usage": None}
    data = []
    completed = False

    def consume(lines):
        nonlocal completed
        raw = "\n".join(lines)
        if raw == "[DONE]":
            completed = True
            return
        try:
            item = json.loads(raw)
        except ValueError as exc:
            raise ProviderOutputError("protocol_error", "无效SSE数据") from exc
        if item.get("error") or item.get("type") == "error":
            raise ProviderOutputError("provider_error", "provider返回流错误")
        metadata["model"] = item.get("model", metadata["model"])
        metadata["usage"] = item.get("usage", metadata["usage"])
        if protocol == "anthropic-messages":
            kind = item.get("type")
            if kind == "message_start":
                metadata.update(model=item["message"].get("model"), usage=item["message"].get("usage"))
            delta = item.get("delta", {})
            text = delta.get("text", "") if kind == "content_block_delta" else ""
            public_reason = ""  # private thinking is not exposed as a reasoning summary
            if kind == "message_delta":
                metadata["finish_reason"] = delta.get("stop_reason")
            if kind == "message_stop":
                completed = True
        else:
            choice = (item.get("choices") or [{}])[0]
            delta = choice.get("delta", {})
            text = delta.get("content") or ""
            public_reason = delta.get("reasoning_summary") or ""
            if choice.get("finish_reason"):
                metadata["finish_reason"] = choice["finish_reason"]
        if text:
            content.append(text)
            emit("output_delta", text)
        if public_reason:
            reasoning.append(public_reason)
            emit("reasoning_summary_delta", public_reason)

    try:
        for raw_line in response:
            line = raw_line.decode("utf-8").rstrip("\r\n")
            if not line:
                if data:
                    consume(data)
                    data = []
            elif line.startswith("data:"):
                data.append(line[5:].lstrip())
        if data:
            consume(data)
    except Exception as exc:
        if isinstance(exc, ProviderOutputError):
            raise
        raise ProviderOutputError("stream_interrupted", "响应流中断，partial已保留") from exc
    if not completed:
        raise ProviderOutputError("stream_interrupted", "响应流未正常结束，partial不得执行")
    metadata["reasoning_summary"] = "".join(reasoning) or None
    return "".join(content), metadata
