"""全局设置：data/settings.json 持久化，优先级 提交参数 > 设置页 > 默认。"""

import json
import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("MGV3_DATA", Path(__file__).parent.parent / "data"))
SETTINGS_FILE = DATA_DIR / "settings.json"
ENV_FILE = DATA_DIR / ".env"
JOBS_DIR = DATA_DIR / "jobs"
DB_FILE = DATA_DIR / "mgv3.db"

DEFAULTS = {
    "llm": {
        "base_url": "https://chat.intern-ai.org.cn/api/v1",
        "api_key": "",
        "model": "intern-latest",
        "max_tokens": 8192,
        "temperature": 0.7,
        "top_p": 0.9,
        "timeout_s": 600,
    },
    "verify": {
        "do_convert": True,
        "do_golden": True,
        "do_atc": True,
        "do_funcsim": True,
        "do_analyze": True,
        "retry_budget": 3,
    },
    "npu": {
        "tool": "mindcmd",
        "image": "mgv/qiankunbp-svp:5.0.3.17",
        "soc": "Hi3519DV500",
        "compile_mode": "wrapper",
        "native_args": "",
    },
    "pools": {"llm_concurrency": 4, "docker_concurrency": 2},
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_settings() -> dict:
    if SETTINGS_FILE.exists():
        try:
            return _deep_merge(DEFAULTS, json.loads(SETTINGS_FILE.read_text("utf-8")))
        except (json.JSONDecodeError, OSError):
            pass
    return json.loads(json.dumps(DEFAULTS))


def save_settings(cfg: dict) -> dict:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    merged = _deep_merge(load_settings(), cfg)
    SETTINGS_FILE.write_text(json.dumps(merged, ensure_ascii=False, indent=2), "utf-8")
    return merged


def load_api_key() -> str:
    """API key 优先级：环境变量 > data/.env > settings.json。"""
    key = os.environ.get("INTERN_API_KEY", "").strip()
    if key:
        return key
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text("utf-8").splitlines():
            line = line.strip()
            if line.startswith("INTERN_API_KEY="):
                return line.split("=", 1)[1].strip()
    return load_settings()["llm"].get("api_key", "")
