"""App factory FastAPI: middleware dan router. Perakitan objek ada di `container.py` (F52)."""

from collections.abc import Sequence
from typing import Final

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from agent_api.api.deps import current_principal
from agent_api.api.errors import register_exception_handlers
from agent_api.api.routes import (
    artifacts,
    auth,
    datasources,
    health,
    history,
    info,
    invoke,
    memories,
    projects,
    runs,
    skills,
    stream,
    threads,
)
from agent_api.container import build_blueprint
from agent_api.core.settings import ServerSettings
from agent_api.lifespan import build_lifespan
from agent_service.agents.base import BaseAgent
from agent_service.agents.catalog import BUILTIN_PROJECTS, DEFAULT_AGENT_ID, BuiltinProject
from agent_service.harness.skills.registry import SkillRegistry
from agent_service.schema.headers import THREAD_ID_HEADER

APP_TITLE: Final = "Agent Service"
# Token dikirim lewat header Authorization, bukan cookie, jadi credentials CORS tidak dibutuhkan.
CORS_ALLOWED_METHODS: Final = ["GET", "POST", "PATCH", "DELETE"]
CORS_ALLOWED_HEADERS: Final = ["Authorization", "Content-Type"]


def create_app(
    settings: ServerSettings | None = None,
    agents: Sequence[BaseAgent] | None = None,
    default_agent_id: str = DEFAULT_AGENT_ID,
    builtin_projects: Sequence[BuiltinProject] = BUILTIN_PROJECTS,
    skill_registry: SkillRegistry | None = None,
) -> FastAPI:
    """Bangun app FastAPI. Tidak ada koneksi atau load agent sebelum lifespan berjalan.

    Dipakai uvicorn sebagai factory (`--factory`), sehingga `ServerSettings` dibaca saat app dibuat,
    bukan saat module di-import. Argumen selain `settings` diteruskan ke `build_blueprint`.

    Raises:
        DefaultAgentNotRegisteredError: Jika `default_agent_id` tidak ada di `agents`.
        InvalidDataSourcesFileError: Jika `DATA_SOURCES_FILE` ada tetapi tidak valid.

    >>> settings = ServerSettings(_env_file=None, use_fake_model=True, jwt_secret="x" * 32)
    >>> create_app(settings).title
    'Agent Service'
    """
    resolved_settings = ServerSettings() if settings is None else settings
    blueprint = build_blueprint(
        resolved_settings, agents, default_agent_id, builtin_projects, skill_registry
    )
    app = FastAPI(title=APP_TITLE, lifespan=build_lifespan(blueprint))
    register_exception_handlers(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_methods=CORS_ALLOWED_METHODS,
        allow_headers=CORS_ALLOWED_HEADERS,
        expose_headers=[THREAD_ID_HEADER],
    )
    app.include_router(health.router)
    app.include_router(auth.router)
    protected = [Depends(current_principal)]
    app.include_router(info.router, dependencies=protected)
    app.include_router(invoke.router, dependencies=protected)
    app.include_router(stream.router, dependencies=protected)
    app.include_router(history.router, dependencies=protected)
    app.include_router(threads.router, dependencies=protected)
    app.include_router(projects.router, dependencies=protected)
    app.include_router(skills.router, dependencies=protected)
    app.include_router(memories.router, dependencies=protected)
    app.include_router(runs.router, dependencies=protected)
    app.include_router(artifacts.router, dependencies=protected)
    app.include_router(datasources.router, dependencies=protected)
    return app
