import pytest
from agent_api.core.registry import RegistryFrozenError
from agent_api.core.settings import ServerSettings
from agent_api.providers.search import (
    SEARCH_FIRECRAWL,
    SEARCH_NONE,
    search_provider_key,
    search_registry,
)

from agent_service.agents.tools.web_search import FirecrawlSearch, UnconfiguredSearch


def make_settings(test_jwt_secret: str, firecrawl_api_key: str | None = None) -> ServerSettings:
    return ServerSettings(
        _env_file=None,
        use_fake_model=True,
        jwt_secret=test_jwt_secret,
        firecrawl_api_key=firecrawl_api_key,
    )


def test_key_follows_the_firecrawl_api_key(test_jwt_secret: str) -> None:
    assert search_provider_key(make_settings(test_jwt_secret)) == SEARCH_NONE
    assert search_provider_key(make_settings(test_jwt_secret, "fc-test")) == SEARCH_FIRECRAWL


def test_each_key_resolves_to_its_backend(test_jwt_secret: str) -> None:
    registry = search_registry()
    settings = make_settings(test_jwt_secret, "fc-test")

    assert isinstance(registry.resolve(SEARCH_FIRECRAWL, settings), FirecrawlSearch)
    assert isinstance(registry.resolve(SEARCH_NONE, settings), UnconfiguredSearch)


def test_firecrawl_without_api_key_is_rejected(test_jwt_secret: str) -> None:
    with pytest.raises(ValueError, match="FIRECRAWL_API_KEY"):
        search_registry().resolve(SEARCH_FIRECRAWL, make_settings(test_jwt_secret))


def test_registry_is_frozen() -> None:
    with pytest.raises(RegistryFrozenError):
        search_registry().register("extra", lambda settings: UnconfiguredSearch())
