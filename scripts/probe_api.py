"""Read a key from stdin, probe configured APIs, save outside the repository.

Never pass credentials as command line arguments. Output contains no request headers.
"""
import argparse
import json
import os
import shlex
import sys
import urllib.error
import urllib.request
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--env-file", required=True)
    args = parser.parse_args()
    key = sys.stdin.readline().strip()
    if not key:
        raise SystemExit("No credential received")
    path = Path(args.env_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("export INTERN_API_KEY=" + shlex.quote(key) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)
    for protocol, endpoint in [("openai-completions", "https://chat.intern-ai.org.cn/api/v1/chat/completions"), ("anthropic-messages", "https://chat.intern-ai.org.cn/v1/messages")]:
        payload = {"model": "intern-latest", "messages": [{"role": "user", "content": "Reply with exactly OK."}], "max_tokens": 64}
        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + key}
        if protocol == "anthropic-messages":
            headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
        try:
            req = urllib.request.Request(endpoint, data=json.dumps(payload).encode(), headers=headers)
            with urllib.request.urlopen(req, timeout=60) as response:
                data = json.load(response)
                print(json.dumps({"protocol": protocol, "http_status": response.status, "model": data.get("model"), "response_shape": sorted(data), "has_content": bool(data.get("choices") or data.get("content"))}), flush=True)
        except urllib.error.HTTPError as exc:
            print(json.dumps({"protocol": protocol, "http_status": exc.code}), flush=True)
        except Exception as exc:
            print(json.dumps({"protocol": protocol, "error_type": type(exc).__name__}), flush=True)


if __name__ == "__main__":
    main()
