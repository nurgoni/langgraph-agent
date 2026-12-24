"""Service `sandbox-runner` (keputusan user F37): satu-satunya proses yang memegang akses Docker.

App FastAPI kecil dengan `POST /execute` dan `DELETE /sessions/{session_id}` yang hanya menerima
token bersama (`SANDBOX_TOKEN`). Service ini tidak di-expose ke host; agent-service memanggilnya
lewat jaringan internal compose.

Runner bersifat stateful sejak F49: ia memegang peta thread → kernel Python (`KernelPool`), jadi
harus berjalan sebagai satu replika (ADR 0007).
"""

import asyncio
import contextlib
import logging
import secrets
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Annotated, Final

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from agent_api.sandbox_runner.settings import SandboxRunnerSettings
from agent_service.sandbox.docker import DockerEngine, DockerSandbox, unix_socket_client
from agent_service.sandbox.kernels import KernelPolicy, KernelPool, KernelSandbox
from agent_service.sandbox.model import ExecutionRequest, ExecutionResult, Sandbox, SandboxError

logger = logging.getLogger(__name__)

APP_TITLE: Final = "Sandbox Runner"
# Jeda pemeriksaan kernel idle. Kernel yang kedaluwarsa juga dihentikan saat sel berikutnya masuk.
KERNEL_REAP_INTERVAL_SECONDS: Final = 60

bearer_scheme = HTTPBearer(auto_error=False)


def create_runner_app(settings: SandboxRunnerSettings, sandbox: Sandbox | None = None) -> FastAPI:
    """Bangun app runner. Client Docker dibuat di lifespan, bukan saat import.

    Args:
        settings: Konfigurasi runner.
        sandbox: Sandbox untuk test. Default: `KernelSandbox` (kernel per thread untuk Python
            bersesi, `DockerSandbox` sekali pakai untuk sisanya) lewat `docker_socket`.

    >>> app = create_runner_app(SandboxRunnerSettings(_env_file=None, sandbox_token="t" * 32))
    >>> app.title
    'Sandbox Runner'
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        if sandbox is not None:
            app.state.sandbox = sandbox
            yield
            return
        async with docker_sandbox(settings) as default_sandbox:
            app.state.sandbox = default_sandbox
            yield

    app = FastAPI(title=APP_TITLE, lifespan=lifespan)
    app.state.settings = settings
    protected = [Depends(require_token)]
    app.add_api_route("/health", health, methods=["GET"])
    app.add_api_route("/execute", execute, methods=["POST"], dependencies=protected)
    app.add_api_route(
        "/sessions/{session_id:path}",
        end_session,
        methods=["DELETE"],
        status_code=status.HTTP_204_NO_CONTENT,
        dependencies=protected,
    )
    return app


@asynccontextmanager
async def docker_sandbox(settings: SandboxRunnerSettings) -> AsyncGenerator[Sandbox]:
    """Sandbox Docker asli, beserta pembersihan kernel idle di background.

    Kernel sisa runner sebelumnya dihapus saat start, dan semua kernel dihentikan saat shutdown.
    """
    engine = DockerEngine(unix_socket_client(settings.docker_socket))
    policy = KernelPolicy(settings.kernel_idle_ttl_seconds, settings.kernel_max_active)
    kernels = KernelPool(engine, settings.sandbox_image, policy=policy)
    removed = await kernels.remove_orphans()
    logger.info(
        "Sandbox runner uses image %s (removed %d leftover kernels)",
        settings.sandbox_image,
        removed,
    )
    reaper = asyncio.create_task(reap_idle_kernels(kernels, KERNEL_REAP_INTERVAL_SECONDS))
    try:
        yield KernelSandbox(DockerSandbox(engine, settings.sandbox_image), kernels)
    finally:
        reaper.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await reaper
        await kernels.aclose()
        await engine.aclose()


async def reap_idle_kernels(kernels: KernelPool, interval_seconds: float) -> None:
    """Hentikan kernel yang idle melewati TTL, setiap `interval_seconds`, sampai dibatalkan.

    Kegagalan menghapus container hanya dicatat oleh `DockerEngine.remove`, jadi loop ini tidak
    berhenti karena Docker sesaat gagal.
    """
    while True:
        await asyncio.sleep(interval_seconds)
        stopped = await kernels.stop_idle()
        if stopped:
            logger.info("Stopped %d idle Python kernels", stopped)


def require_token(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> None:
    """Tolak request tanpa token bersama yang benar (401).

    Raises:
        HTTPException: Jika header `Authorization` tidak ada atau token salah.
    """
    settings: SandboxRunnerSettings = request.app.state.settings
    expected = settings.sandbox_token.get_secret_value()
    if credentials is None or not secrets.compare_digest(credentials.credentials, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid sandbox token")


async def health() -> dict[str, str]:
    """Health check untuk compose."""
    return {"status": "ok"}


async def execute(request: Request, execution: ExecutionRequest) -> ExecutionResult:
    """Jalankan satu eksekusi. Timeout dibatasi `SANDBOX_MAX_TIMEOUT_SECONDS`.

    Raises:
        HTTPException: 503 jika Docker gagal menjalankan container atau kernel.
    """
    settings: SandboxRunnerSettings = request.app.state.settings
    sandbox: Sandbox = request.app.state.sandbox
    limited = min(execution.timeout_seconds, settings.sandbox_max_timeout_seconds)
    try:
        return await sandbox.execute(execution.model_copy(update={"timeout_seconds": limited}))
    except SandboxError as error:
        logger.warning("Sandbox execution failed: %s", error)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error


async def end_session(request: Request, session_id: str) -> Response:
    """Hentikan kernel milik sesi (thread dihapus, F49). Sesi tanpa kernel tetap 204.

    Raises:
        HTTPException: 503 jika Docker gagal menghentikan kernel.
    """
    sandbox: Sandbox = request.app.state.sandbox
    try:
        await sandbox.end_session(session_id)
    except SandboxError as error:
        logger.warning("Cannot end sandbox session: %s", error)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)
