"""Provider penyimpanan isi file artifact (FR-46, F52).

Saat ini hanya `local`, yaitu directory `ARTIFACT_DIR`. Registry tetap dibuat supaya backend lain
(misalnya object storage) cukup didaftarkan disini, tanpa mengubah container.

>>> settings = ServerSettings(_env_file=None, use_fake_model=True, jwt_secret="x" * 32)
>>> artifact_store_registry().keys(), artifact_store_provider_key(settings)
(['local'], 'local')
"""

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Final

from agent_api.core.registry import Registry
from agent_api.core.settings import ServerSettings
from agent_service.files.artifacts import ArtifactStore, LocalArtifactStore

ARTIFACT_STORE_LOCAL: Final = "local"

type ArtifactStoreContext = AbstractAsyncContextManager[ArtifactStore]


def artifact_store_registry() -> Registry[ArtifactStoreContext]:
    """Registry beku berisi semua backend penyimpanan artifact."""
    registry = Registry[ArtifactStoreContext]("artifact store")
    registry.register(ARTIFACT_STORE_LOCAL, _local_artifact_store)
    registry.freeze()
    return registry


def artifact_store_provider_key(settings: ServerSettings) -> str:
    """Selalu `local`, karena belum ada backend yang lain."""
    return ARTIFACT_STORE_LOCAL


@asynccontextmanager
async def _local_artifact_store(settings: ServerSettings) -> AsyncIterator[ArtifactStore]:
    """`LocalArtifactStore` di `ARTIFACT_DIR`, dengan directory yang sudah dibuat."""
    store = LocalArtifactStore(settings.artifact_dir)
    await store.prepare()
    yield store
