"""Composition root: satu-satunya tempat object server dirakit dan provider di-resolve (F52).

Perakitan terjadi dalam dua tahap, karena graph agent harus sudah ada saat `create_app`:

1. `build_blueprint` (sinkron, saat `create_app`): settings, skill registry, registry data source
    (belum dibuka), dan daftar agent beserta tool-nya.
2. `build_container` (async, di lifespan): membuka resource (database, checkpointer, store,
    sandbox, artifact_store), lalu merakit repository dan service menjadi `AppContainer`.

Module ini tidak meng-import FastAPI, jadi container bisa dibangun di test tanpa server.

>>> settings = ServerSettings(_env_file=None, use_fake_model=True, jwt_secret="x" * 32)
>>> blueprint = build_blueprint(settings)
>>> blueprint.default_agent_id, "supervisor" in [agent.agent_id for agent in blueprint.agents]
('chatbot', True)
"""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.store.postgres.aio import AsyncPostgresStore
from sqlalchemy.ext.asyncio import AsyncEngine

from agent_api.core.settings import ServerSettings
from agent_api.providers.artifact_store import artifact_store_provider_key, artifact_store_registry
from agent_api.providers.sandbox import sandbox_provider_key, sandbox_registry
from agent_api.providers.search import search_provider_key, search_registry
from agent_api.services.artifacts import ArtifactService
from agent_api.services.auth import Authenticator
from agent_api.services.projects import ProjectService
from agent_api.services.sandbox_sessions import SandboxSessionCleanup
from agent_api.services.threads import ThreadDataCleanup, ThreadRepository
from agent_service.agents.base import BaseAgent
from agent_service.agents.catalog import (
    BUILTIN_PROJECTS,
    DEFAULT_AGENT_ID,
    BuiltinProject,
    create_default_agents,
)
from agent_service.agents.registry import AgentRegistry
from agent_service.agents.tools.data import DataAccess, DataToolkit
from agent_service.core.env import EnvReader
from agent_service.datasource.registry import DataSourceRegistry, load_entries
from agent_service.files.artifacts import ArtifactStore
from agent_service.harness.context_policy import ContextPolicy
from agent_service.harness.skills.registry import SkillRegistry
from agent_service.harness.skills.sources import BUILTIN_SKILLS_DIR, FilesystemSkillSource
from agent_service.harness.skills.toolkit import SkillToolkit
from agent_service.harness.tool_guard import ToolFailureGuard
from agent_service.harness.workspace import WorkspaceToolkit
from agent_service.llm.factory import ModelFactory
from agent_service.memory.artifacts import ArtifactRepository
from agent_service.memory.checkpointer import CheckpointerProvider
from agent_service.memory.database import DatabaseEngineProvider
from agent_service.memory.migrator import ensure_database_migrated
from agent_service.memory.projects import ProjectRepository
from agent_service.memory.store import StoreProvider
from agent_service.memory.thread_metadata import ThreadMetadataRepository
from agent_service.memory.traces import RunTraceRepository
from agent_service.memory.user_memories import UserMemoryRepository
from agent_service.memory.users import UserRepository
from agent_service.memory.workspace import PostgresWorkspace
from agent_service.sandbox.model import Sandbox


class DefaultAgentNotRegisteredError(ValueError):
    """Agent default tidak ada di daftar agent yang akan didaftarkan."""


@dataclass(frozen=True)
class AppBlueprint:
    """Bagian app yang dibangun sinkron saat `create_app`, sebelum lifespan berjalan."""

    settings: ServerSettings
    agents: tuple[BaseAgent, ...]
    default_agent_id: str
    builtin_projects: tuple[BuiltinProject, ...]
    skill_registry: SkillRegistry
    data_sources: DataSourceRegistry


@dataclass(frozen=True)
class AppContainer:
    """Semua object scope process yang dipakai route. Dibuat sekali per lifespan, tidak berubah."""

    settings: ServerSettings
    default_agent_id: str
    skill_registry: SkillRegistry
    data_source_registry: DataSourceRegistry
    model_factory: ModelFactory
    agent_registry: AgentRegistry
    authenticator: Authenticator
    thread_repository: ThreadRepository
    project_service: ProjectService
    artifact_service: ArtifactService
    memory_repository: UserMemoryRepository
    trace_repository: RunTraceRepository


@dataclass(frozen=True)
class _Resources:
    """Resource yang dibuka di lifespan dan ditutup saat shutdown."""

    engine: AsyncEngine
    checkpointer: AsyncPostgresSaver
    store: AsyncPostgresStore
    sandbox: Sandbox | None
    artifact_store: ArtifactStore


def build_blueprint(
    settings: ServerSettings,
    agents: Sequence[BaseAgent] | None = None,
    default_agent_id: str = DEFAULT_AGENT_ID,
    builtin_projects: Sequence[BuiltinProject] = BUILTIN_PROJECTS,
    skill_registry: SkillRegistry | None = None,
) -> AppBlueprint:
    """Siapkan semua yang dibutuhkan sebelum lifespan, tanpa membuka koneksi.

    Args:
        settings: Konfigurasi server.
        agents: Agent yang didaftarkan. Default: `create_default_agents()` dengan tool dari
            settings (lihat `build_default_agents`).
        default_agent_id: Agent untuk `/info` dan route tanpa `{agent_id}`.
        builtin_projects: Project built-in yang di-seed saat startup.
        skill_registry: Registry skill. Default: skill built-in dari folder package.

    Raises:
        DefaultAgentNotRegisteredError: Jika `default_agent_id` tidak ada di `agents`.
        InvalidDataSourcesFileError: Jika `DATA_SOURCES_FILE` ada tetapi tidak valid.
    """
    skills = _default_skill_registry() if skill_registry is None else skill_registry
    data_sources = _data_source_registry(settings)
    if agents is None:
        agents = build_default_agents(settings, skills, data_sources)
    agent_ids = [agent.agent_id for agent in agents]
    if default_agent_id not in agent_ids:
        raise DefaultAgentNotRegisteredError(
            f"Default agent {default_agent_id!r} is not in registered agents {agent_ids}"
        )
    return AppBlueprint(
        settings, tuple(agents), default_agent_id, tuple(builtin_projects), skills, data_sources
    )


def build_default_agents(
    settings: ServerSettings, skills: SkillRegistry, data_sources: DataSourceRegistry
) -> list[BaseAgent]:
    """
    Agent bawaan dengan tool yang di konfigurasi dari settings.

    Web search dari provider search, anggaran riwayat, `CONTEXT_MAX_TOKENS`, tool file workspace
    dengan batas `TOOL_OUTPUT_MAX_TOKENS`, batas kegagalan `TOOL_MAX_CONSECUTIVE_ERRORS`, dan tool
    data dari `DATA_SOURCES_FILE`.
    """
    search = search_registry().resolve(search_provider_key(settings), settings)
    data_access = DataAccess(data_sources, settings.sql_max_rows, settings.profile_exact_max_rows)
    return create_default_agents(
        search,
        SkillToolkit(skills),
        ContextPolicy(max_tokens=settings.context_max_tokens),
        _workspace_toolkit(settings),
        ToolFailureGuard(settings.tool_max_consecutive_errors),
        DataToolkit(data_access),
    )


@asynccontextmanager
async def build_container(blueprint: AppBlueprint) -> AsyncIterator[AppContainer]:
    """Buka resource lifespan dan hasilkan `AppContainer`, lalu tutup semuanya saat keluar.

    Args:
        blueprint: Hasil `build_blueprint` dari `create_app`.

    Yields:
        Container beku berisi semua objek scope process.

    Raises:
        DatabaseNotMigratedError: Jika migrasi belum dijalankan.
    """
    settings = blueprint.settings
    database_url = settings.database_url.get_secret_value()
    sandbox_context = sandbox_registry().resolve(sandbox_provider_key(settings), settings)
    artifact_store_context = artifact_store_registry().resolve(
        artifact_store_provider_key(settings), settings
    )
    await blueprint.skill_registry.load()
    await blueprint.data_sources.open()
    try:
        async with (
            DatabaseEngineProvider(database_url) as engine,
            CheckpointerProvider(database_url) as checkpointer,
            StoreProvider(database_url) as store,
            sandbox_context as sandbox,
            artifact_store_context as artifact_store,
        ):
            await ensure_database_migrated(engine)
            resources = _Resources(engine, checkpointer, store, sandbox, artifact_store)
            yield await _assemble(blueprint, resources)
    finally:
        await blueprint.data_sources.close()


async def _assemble(blueprint: AppBlueprint, resources: _Resources) -> AppContainer:
    """Rakit repository dan service dari resource yang sudah terbuka, lalu muat agent."""
    settings = blueprint.settings
    engine = resources.engine
    model_factory = ModelFactory(settings)
    agent_registry = AgentRegistry(model_factory, resources.checkpointer, resources.store)
    for agent in blueprint.agents:
        agent_registry.register(agent)
    await agent_registry.load_all()
    workspace = PostgresWorkspace(engine, settings.artifact_max_bytes)
    artifact_service = ArtifactService(
        ArtifactRepository(engine),
        resources.artifact_store,
        settings.artifact_max_bytes,
        workspace,
        resources.sandbox,
    )
    thread_repository = ThreadRepository(
        resources.checkpointer,
        ThreadMetadataRepository(engine),
        cleanups=_thread_cleanups(artifact_service, workspace, resources.sandbox),
    )
    project_service = ProjectService(
        ProjectRepository(engine),
        thread_repository,
        agent_registry,
        model_factory,
        blueprint.skill_registry,
        blueprint.data_sources,
    )
    await project_service.seed_builtin(blueprint.builtin_projects)
    return AppContainer(
        settings=settings,
        default_agent_id=blueprint.default_agent_id,
        skill_registry=blueprint.skill_registry,
        data_source_registry=blueprint.data_sources,
        model_factory=model_factory,
        agent_registry=agent_registry,
        authenticator=_authenticator(settings, engine),
        thread_repository=thread_repository,
        project_service=project_service,
        artifact_service=artifact_service,
        memory_repository=UserMemoryRepository(resources.store),
        trace_repository=RunTraceRepository(engine),
    )


def _thread_cleanups(
    artifact_service: ArtifactService, workspace: PostgresWorkspace, sandbox: Sandbox | None
) -> list[ThreadDataCleanup]:
    """Data lain yang ikut dihapus bersama thread: artifact, workspace, dan kernel (F49)."""
    cleanups: list[ThreadDataCleanup] = [artifact_service, workspace]
    if sandbox is not None:
        cleanups.append(SandboxSessionCleanup(sandbox))
    return cleanups


def _default_skill_registry() -> SkillRegistry:
    """Registry berisi built-in dari `skills/builtin/` (belum dimuat)."""
    return SkillRegistry([FilesystemSkillSource(BUILTIN_SKILLS_DIR)])


def _data_source_registry(settings: ServerSettings) -> DataSourceRegistry:
    """Registry data source dari `DATA_SOURCES_FILE`, belum dibuka (F39).

    Raises:
        InvalidDataSourcesFileError: Jika file ada tetapi tidak valid.
    """
    entries = load_entries(settings.data_sources_file)
    return DataSourceRegistry(
        entries,
        EnvReader(),
        settings.sql_timeout_seconds,
        base_dir=settings.data_sources_file.parent,
    )


def _workspace_toolkit(settings: ServerSettings) -> WorkspaceToolkit:
    """Tool file workspace, ditambah tool eksekusi jika `SANDBOX_URL` diisi (F37)."""
    timeout = settings.sandbox_timeout_seconds if settings.sandbox_url is not None else None
    return WorkspaceToolkit(settings.tool_output_max_tokens, execution_timeout_seconds=timeout)


def _authenticator(settings: ServerSettings, engine: AsyncEngine) -> Authenticator:
    """`Authenticator` dengan `JWT_SECRET` dan `JWT_TTL_SECONDS`."""
    return Authenticator(
        UserRepository(engine), settings.jwt_secret.get_secret_value(), settings.jwt_ttl_seconds
    )
