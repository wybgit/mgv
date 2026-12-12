"""全局设置：data/settings.json 持久化，优先级 提交参数 > 设置页 > 默认。"""

from copy import deepcopy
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
        "force_discussion": False,
    },
    "npu": {
        "tool": "mindcmd",
        "image": "mgv/qiankunbp-svp:5.0.3.17",
        "soc": "Hi3519DV500",
        "compile_mode": "wrapper",
        "native_args": "",
        "profiles": {
            "Hi3516CV610": {"image": "mgv/qiankunbp-svp:5.0.3.17", "precision": {}},
            "Hi3519DV500": {"image": "swr.cn-north-4.myhuaweicloud.com/hi_spark/qiankunbp:2.1.0-atc-mindcmd",
                            "precision": {}},
        },
    },
    "pools": {"llm_concurrency": 4, "docker_concurrency": 2},
    "git_cases": {"url": "", "branch": "main", "project": "mgv"},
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
            return _deep_merge(deepcopy(DEFAULTS), json.loads(SETTINGS_FILE.read_text("utf-8")))
        except (json.JSONDecodeError, OSError):
            pass
    return deepcopy(DEFAULTS)


def save_settings(cfg: dict) -> dict:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    merged = _deep_merge(load_settings(), cfg)
    for target, profile in cfg.get("npu", {}).get("profiles", {}).items():
        if "precision" in profile:
            merged["npu"]["profiles"][target]["precision"] = profile["precision"]
    write_json(SETTINGS_FILE, merged)
    return merged


def write_json(path: Path, value) -> None:
    from tempfile import NamedTemporaryFile

    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, encoding="utf-8", mode="w", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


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
