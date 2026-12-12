"""设置 API：GET/PUT + LLM 连接测试。"""

from __future__ import annotations

import re

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import config
from ..compare import PrecisionPolicy
from ..git_cases import RepositorySettings
from ..harness.target import TARGET_PATTERN
from ..tools.mindcmd_adapter import ToolError, docker_output, resolve_image, validate_image

router = APIRouter()


class DockerTestBody(BaseModel):
    image: str | None = None


def create_settings_router() -> APIRouter:
    r = APIRouter()

    @r.get("/api/settings")
    async def get_settings():
        cfg = config.load_settings()
        cfg["llm"]["api_key"] = bool(cfg["llm"].get("api_key"))  # 脱敏
        return cfg

    @r.put("/api/settings")
    async def put_settings(cfg: dict):
        cfg.pop("scenarios", None)  # The scenario catalog has its own write endpoint.
        if "verify" in cfg:
            verify = cfg["verify"]
            if not isinstance(verify, dict) or (
                "force_discussion" in verify and not isinstance(verify["force_discussion"], bool)
            ):
                raise HTTPException(422, "强制开启讨论须为布尔值")
        if "git_cases" in cfg:
            try:
                cfg["git_cases"] = RepositorySettings.model_validate(cfg["git_cases"]).checked().model_dump()
            except ValueError as exc:
                raise HTTPException(422, "用例 Git 仓库配置无效，请检查地址、分支和工程目录") from exc
        if "image" in cfg.get("npu", {}):
            try:
                cfg["npu"]["image"] = validate_image(cfg["npu"]["image"])
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        profiles = cfg.get("npu", {}).get("profiles", {})
        try:
            known = config.load_settings()["npu"]["profiles"]
            for target, profile in profiles.items():
                if not re.fullmatch(TARGET_PATTERN, target) or not isinstance(profile, dict):
                    raise ValueError("验证后端档案名称或格式无效")
                if target not in known and "image" not in profile:
                    raise ValueError("新增验证后端档案需要提供镜像")
                if "image" in profile:
                    profile["image"] = validate_image(profile["image"])
                if "precision" in profile:
                    profile["precision"] = PrecisionPolicy.model_validate(profile["precision"]).model_dump(mode="json")
        except (ValueError, AttributeError) as exc:
            raise HTTPException(422, str(exc)) from exc
        if cfg.get("llm", {}).get("api_key") is True:  # 前端原样回传脱敏值
            cfg["llm"]["api_key"] = config.load_settings()["llm"].get("api_key", "")
        merged = config.save_settings(cfg)
        merged["llm"]["api_key"] = bool(merged["llm"].get("api_key"))
        return merged

    @r.post("/api/settings/test-docker")
    async def test_docker(body: DockerTestBody):
        try:
            image = validate_image(body.image if body.image is not None else config.load_settings()["npu"]["image"])
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        try:
            version = await docker_output("info", "--format", "{{.ServerVersion}}")
        except ToolError as exc:
            return {"ok": False, "docker_ok": False, "error": str(exc)}
        try:
            image_id = await resolve_image(image)
        except ToolError as exc:
            return {"ok": False, "docker_ok": True, "version": version,
                    "image": image, "error": str(exc)}
        return {"ok": True, "docker_ok": True, "version": version, "image": image, "image_id": image_id}

    @r.post("/api/settings/test-llm")
    async def test_llm():
        s = config.load_settings()
        base = s["llm"]["base_url"].rstrip("/")
        key = config.load_api_key()
        if not key:
            return {"ok": False, "error": "API key 未配置（INTERN_API_KEY 或 settings.llm.api_key）"}
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.get(f"{base}/models",
                                        headers={"Authorization": f"Bearer {key}"})
            if resp.status_code == 200:
                models = [m.get("id") for m in resp.json().get("data", [])]
                return {"ok": True, "models": models}
            return {"ok": False, "error": f"HTTP {resp.status_code}: {resp.text[:200]}"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)[:200]}

    return r
