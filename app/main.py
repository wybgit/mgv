"""应用装配：路由注册、静态托管（web/dist + netron）、启动恢复。"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import DB_FILE, JOBS_DIR
from .core.events import EventStore
from .core.runner import JobManager
from .llm.client import LLMClient
from .tools.mindcmd_adapter import MindcmdTool

STORE: EventStore | None = None
MANAGER: JobManager | None = None


def _netron_dist() -> Path | None:
    """netron 包内置前端（离线模型可视化，零 CDN 依赖）。"""
    try:
        import netron
        d = Path(netron.__file__).parent
        return d if (d / "index.html").exists() else None
    except ImportError:
        return None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global STORE, MANAGER
    STORE = EventStore(DB_FILE)
    await STORE.open()
    MANAGER = JobManager(store=STORE, llm=LLMClient(), tool=MindcmdTool())
    await MANAGER.recover_on_startup()  # 运行中 → interrupted，产物保留
    yield
    await MANAGER.shutdown()
    await STORE.close()


def build_app(web_dist: Path | None = None) -> FastAPI:
    app = FastAPI(title="mgv3", lifespan=lifespan)

    from .api.artifacts import create_artifacts_router
    from .api.events import create_events_router
    from .api.graph import create_graph_router
    from .api.harness import create_harness_router
    from .api.jobs import create_jobs_router
    from .api.settings import create_settings_router
    from .api.seeds import create_seed_router
    from .api.project import create_project_router
    from .api.git_cases import create_git_cases_router

    app.include_router(create_jobs_router(lambda: MANAGER, lambda: STORE))
    app.include_router(create_events_router(lambda: STORE))
    app.include_router(create_settings_router())
    app.include_router(create_artifacts_router())
    app.include_router(create_graph_router())
    app.include_router(create_harness_router(lambda: MANAGER))
    app.include_router(create_seed_router(lambda: MANAGER))
    app.include_router(create_project_router(lambda: MANAGER))
    app.include_router(create_git_cases_router(lambda: MANAGER))

    # netron 静态前端先于 SPA 兜底注册（FastAPI 按注册顺序匹配）
    nd = _netron_dist()
    if nd is not None:
        app.mount("/netron", StaticFiles(directory=nd, html=True), name="netron")

    dist = web_dist if web_dist is not None else Path(__file__).parent.parent / "web" / "dist"
    if dist.exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{full_path:path}")
        async def spa(full_path: str):
            target = (dist / full_path).resolve()
            if full_path and target.is_file() and dist.resolve() in target.parents:
                return FileResponse(target)
            return FileResponse(dist / "index.html")
    return app


app = build_app()
