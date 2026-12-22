import pytest
from agent_api.core.registry import (
    DuplicateProviderError,
    Registry,
    RegistryFrozenError,
    UnknownProviderError,
)
from agent_api.core.settings import ServerSettings


@pytest.fixture
def server_settings(test_jwt_secret: str) -> ServerSettings:
    return ServerSettings(_env_file=None, use_fake_model=True, jwt_secret=test_jwt_secret)


def port_of(settings: ServerSettings) -> int:
    return settings.port


def test_resolve_calls_the_factory_with_settings(server_settings: ServerSettings) -> None:
    registry = Registry[int]("port")
    registry.register("port", port_of)

    assert registry.resolve("port", server_settings) == server_settings.port


def test_duplicate_key_is_rejected() -> None:
    registry = Registry[int]("port")
    registry.register("port", port_of)

    with pytest.raises(DuplicateProviderError, match="port provider 'port' is already"):
        registry.register("port", port_of)


def test_registration_after_freeze_is_rejected() -> None:
    registry = Registry[int]("port")
    registry.register("port", port_of)
    registry.freeze()

    with pytest.raises(RegistryFrozenError, match="'late'"):
        registry.register("late", port_of)
    assert registry.keys() == ["port"]


def test_unknown_key_lists_the_available_keys(server_settings: ServerSettings) -> None:
    registry = Registry[int]("port")
    registry.register("b", port_of)
    registry.register("a", port_of)

    with pytest.raises(UnknownProviderError, match="'c', available: a, b"):
        registry.resolve("c", server_settings)
