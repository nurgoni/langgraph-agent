from pathlib import Path

from agent_api.core.settings import ServerSettings
from agent_api.providers.artifact_store import (
    ARTIFACT_STORE_LOCAL,
    artifact_store_provider_key,
    artifact_store_registry,
)

from agent_service.files.artifacts import LocalArtifactStore


async def test_local_store_creates_its_directory(tmp_path: Path, test_jwt_secret: str) -> None:
    artifact_dir = tmp_path / "artifacts"
    settings = ServerSettings(
        _env_file=None, use_fake_model=True, jwt_secret=test_jwt_secret, artifact_dir=artifact_dir
    )

    key = artifact_store_provider_key(settings)
    async with artifact_store_registry().resolve(key, settings) as store:
        assert key == ARTIFACT_STORE_LOCAL
        assert isinstance(store, LocalArtifactStore)
        assert artifact_dir.is_dir()
