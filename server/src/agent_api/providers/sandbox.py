"""Provider sandbox eksekusi kode untuk tool `run_python` dan `run_shell` (F37, F52).

Key: `remote` jika `SANDBOX_URL` diisi, selain itu `none`. Factory menghasilkan async context
manager, karena client ke `sandbox-runner` dibuka dan ditutup bersama lifespan. Provider `none`
menghasilkan `None`, dan tool eksekusi tidak di bind ke agent.

>>> settings = ServerSettings(_env_file=None, use_fake_model=True, jwt_secret="x" * 32)
>>> sandbox_registry().keys(), sandbox_provider_key(settings)
(['none', 'remote'], 'none')
"""

import logging
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager, nullcontext
from typing import Final

from agent_api.core.registry import Registry
from agent_api.core.settings import ServerSettings
from agent_service.sandbox.model import Sandbox
from agent_service.sandbox.remote import RemoteSandbox

logger = logging.getLogger(__name__)

SANDBOX_REMOTE: Final = "remote"
SANDBOX_NONE: Final = "none"

type SandboxContext = AbstractAsyncContextManager[Sandbox | None]


def sandbox_registry() -> Registry[SandboxContext]:
    """Registry beku berisi semua provider sandbox."""
    registry = Registry[SandboxContext]("sandbox")
    registry.register(SANDBOX_REMOTE, _remote_sandbox)
    registry.register(SANDBOX_NONE, _no_sandbox)
    registry.freeze()
    return registry


def sandbox_provider_key(settings: ServerSettings) -> str:
    """`remote` jika `SANDBOX_URL` diisi, selain itu `none`"""
    if settings.sandbox_url is None:
        return SANDBOX_NONE
    return SANDBOX_REMOTE


@asynccontextmanager
async def _remote_sandbox(settings: ServerSettings) -> AsyncIterator[Sandbox | None]:
    """`RemoteSandbox` ke `sandbox-runner`, ditutup saat block `async with` selesai.

    Raises:
        ValueError: Jika `SANDBOX_URL` atau `SANDBOX_TOKEN` kosong.
    """
    if settings.sandbox_url is None or settings.sandbox_token is None:
        raise ValueError("SANDBOX_URL and SANDBOX_TOKEN are required for the remote sandbox")
    token = settings.sandbox_token.get_secret_value()
    async with RemoteSandbox(settings.sandbox_url, token) as sandbox:
        logger.info("Code execution uses the sandbox runner at %s", settings.sandbox_url)
        yield sandbox


def _no_sandbox(settings: ServerSettings) -> SandboxContext:
    """Context manager yang menghasilkan `None`: eksekusi kode tidak tersedia."""
    return nullcontext(None)
