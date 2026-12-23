"""Lifespan FastAPI: membuka `AppContainer` saat startup dan menaruhnya di `app.state` (F52).

Satu-satunya penulis `app.state`. Semua perakitan ada di `container.py`, jadi lifespan hanya
menghubungkan siklus hidup FastAPI dengan `build_container`.
"""

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI

from agent_api.container import AppBlueprint, build_container

logger = logging.getLogger(__name__)

type Lifespan = Callable[[FastAPI], AbstractAsyncContextManager[None]]


def build_lifespan(blueprint: AppBlueprint) -> Lifespan:
    """Buat lifespan yang membuka container dari `blueprint` selama app berjalan."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with build_container(blueprint) as container:
            app.state.container = container
            yield
        logger.info("Service shut down")

    return lifespan
