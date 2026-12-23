"""Dependency FastAPI: object service dari `AppContainer`, dengan tipe yang jelas (F52).

`get_container` satu-satunya yang membaca `app.state`. Getter lain menurunkan dari container,
jadi route tidak pernah tahu dimana container disimpan.

>>> from types import SimpleNamespace
>>> app = SimpleNamespace(state=SimpleNamespace(container="the-container"))
>>> get_container(Request({"type": "http", "app": app}))
'the-container'
"""

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from agent_api.container import AppContainer
from agent_api.core.settings import ServerSettings
from agent_api.services.artifacts import ArtifactService
from agent_api.services.auth import Authenticator, InvalidTokenError, Principal
from agent_api.services.projects import ProjectService
from agent_api.services.threads import ThreadRepository
from agent_service.agents.registry import AgentRegistry
from agent_service.datasource.registry import DataSourceRegistry
from agent_service.harness.skills.registry import SkillRegistry
from agent_service.llm.factory import ModelFactory
from agent_service.memory.traces import RunTraceRepository
from agent_service.memory.user_memories import UserMemoryRepository

# auto_error=False: header yang hilang dijawab InvalidTokenError (401 + WWW-Authenticate), sama
# seperti token yang salah, bukan 403 bawaan HTTPBearer.
bearer_scheme = HTTPBearer(auto_error=False, description="Access token dari `POST /auth/login`.")


def get_container(request: Request) -> AppContainer:
    """`AppContainer` yang dibuka lifespan. Satu-satunya pembaca `app.state` (F52)."""
    return request.app.state.container


ContainerDep = Annotated[AppContainer, Depends(get_container)]


def get_settings(container: ContainerDep) -> ServerSettings:
    """`ServerSettings` milik app."""
    return container.settings


def get_registry(container: ContainerDep) -> AgentRegistry:
    """`AgentRegistry` berisi semua agent."""
    return container.agent_registry


def get_model_factory(container: ContainerDep) -> ModelFactory:
    """`ModelFactory` milik app."""
    return container.model_factory


def get_thread_repository(container: ContainerDep) -> ThreadRepository:
    """`ThreadRepository` milik app."""
    return container.thread_repository


def get_project_service(container: ContainerDep) -> ProjectService:
    """`ProjectService` milik app."""
    return container.project_service


def get_skill_registry(container: ContainerDep) -> SkillRegistry:
    """`SkillRegistry` yang sudah dimuat."""
    return container.skill_registry


def get_memory_repository(container: ContainerDep) -> UserMemoryRepository:
    """`UserMemoryRepository` milik app."""
    return container.memory_repository


def get_trace_repository(container: ContainerDep) -> RunTraceRepository:
    """`RunTraceRepository` milik app."""
    return container.trace_repository


def get_artifact_service(container: ContainerDep) -> ArtifactService:
    """`ArtifactService` milik app."""
    return container.artifact_service


def get_data_source_registry(container: ContainerDep) -> DataSourceRegistry:
    """`DataSourceRegistry` yang sudah dibuka."""
    return container.data_source_registry


def get_default_agent_id(container: ContainerDep) -> str:
    """ID agent default milik app."""
    return container.default_agent_id


def get_authenticator(container: ContainerDep) -> Authenticator:
    """`Authenticator` milik app."""
    return container.authenticator


def current_principal(
    authenticator: Annotated[Authenticator, Depends(get_authenticator)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> Principal:
    """User pemilik request, dari header `Authorization: Bearer <token>` (FR-33).

    Dipasang per router di `create_app`, dan diminta lagi oleh route yang butuh `user_id`.
    FastAPI meng-cache dependency per request, jadi token hanya diverifikasi sekali.

    Raises:
        InvalidTokenError: Jika header tidak ada atau token tidak valid (401).
    """
    if credentials is None:
        raise InvalidTokenError()
    return authenticator.verify_token(credentials.credentials)


SettingsDep = Annotated[ServerSettings, Depends(get_settings)]
RegistryDep = Annotated[AgentRegistry, Depends(get_registry)]
ModelFactoryDep = Annotated[ModelFactory, Depends(get_model_factory)]
ThreadRepositoryDep = Annotated[ThreadRepository, Depends(get_thread_repository)]
DefaultAgentIdDep = Annotated[str, Depends(get_default_agent_id)]
AuthenticatorDep = Annotated[Authenticator, Depends(get_authenticator)]
ProjectServiceDep = Annotated[ProjectService, Depends(get_project_service)]
SkillRegistryDep = Annotated[SkillRegistry, Depends(get_skill_registry)]
MemoryRepositoryDep = Annotated[UserMemoryRepository, Depends(get_memory_repository)]
TraceRepositoryDep = Annotated[RunTraceRepository, Depends(get_trace_repository)]
ArtifactServiceDep = Annotated[ArtifactService, Depends(get_artifact_service)]
DataSourceRegistryDep = Annotated[DataSourceRegistry, Depends(get_data_source_registry)]
PrincipalDep = Annotated[Principal, Depends(current_principal)]
