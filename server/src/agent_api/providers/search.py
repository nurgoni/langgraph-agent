"""Provider mesin pencari untuk tool `web_search` (F52).

Key dipilih dari konfigurasi yang sudah ada: `firecrawl` jika `FIRECRAWL_API_KEY` diisi, selain
itu `none`. Factory menghasilkan object siap pakai (bukan context manager), karena agent dibangun
saat `create_app`, sebelum lifespan berjalan.

>>> settings = ServerSettings(_env_file=None, use_fake_model=True, jwt_secret="x" * 32)
>>> search_registry().keys(), search_provider_key(settings)
(['firecrawl', 'none'], 'none')
"""

import logging
from typing import Final

from agent_api.core.registry import Registry
from agent_api.core.settings import ServerSettings
from agent_service.agents.tools.web_search import FirecrawlSearch, SearchBackend, UnconfiguredSearch

logger = logging.getLogger(__name__)

SEARCH_FIRECRAWL: Final = "firecrawl"
SEARCH_NONE: Final = "none"


def search_registry() -> Registry[SearchBackend]:
    """Registry beku berisi semua backend pencarian."""
    registry = Registry[SearchBackend]("search")
    registry.register(SEARCH_FIRECRAWL, _firecrawl_search)
    registry.register(SEARCH_NONE, _unconfigured_search)
    registry.freeze()
    return registry


def search_provider_key(settings: ServerSettings) -> str:
    """`firecrawl` jika `FIRECRAWL_API_KEY` diisi, selain itu `none`."""
    if settings.firecrawl_api_key is None:
        return SEARCH_NONE
    return SEARCH_FIRECRAWL


def _firecrawl_search(settings: ServerSettings) -> SearchBackend:
    """Backend Firecrawl dengan key dari settings.

    Raises:
        ValueError: Jika `FIRECRAWL_API_KEY` kosong.
    """
    if settings.firecrawl_api_key is None:
        raise ValueError("FIRECRAWL_API_KEY is required for the firecrawl search provider")
    return FirecrawlSearch(settings.firecrawl_api_key.get_secret_value())


def _unconfigured_search(settings: ServerSettings) -> SearchBackend:
    """Backend pengganti yang menjawab "not configured" di setiap pencarian."""
    logger.warning("FIRECRAWL_API_KEY is not set: the web search tool will be unavailable")
    return UnconfiguredSearch()
