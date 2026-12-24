"""Hentikan kernel Python milik thread saat thread dihapus (F49, FR-61)."""

import logging

from agent_service.sandbox.model import Sandbox, SandboxError

logger = logging.getLogger(__name__)


class SandboxSessionCleanup:
    """`ThreadDataCleanup` yang mengakhiri sesi sandbox thread (kernel per thread).

    Class karena memenuhi protocol `ThreadDataCleanup` yang dipanggil `ThreadRepository`, sama
    seperti `ArtifactService` dan `PostgresWorkspace`. Kegagalan menghubungi runner tidak
    menggagalkan penghapusan thread: kernel itu tetap berhenti sendiri setelah TTL idle.

    >>> import asyncio
    >>> from agent_service.sandbox.fake import FakeSandbox
    >>> from agent_service.sandbox.model import ExecutionResult
    >>> sandbox = FakeSandbox(lambda request: ExecutionResult(exit_code=0))
    >>> asyncio.run(SandboxSessionCleanup(sandbox).delete_thread_data("t1"))
    >>> sandbox.ended_sessions
    ['t1']
    """

    def __init__(self, sandbox: Sandbox) -> None:
        """Inisialisasi cleanup.

        Args:
            sandbox: Sandbox yang memegang kernel per thread (`RemoteSandbox`).
        """
        self._sandbox = sandbox

    async def delete_thread_data(self, thread_id: str) -> None:
        """Hentikan kernel milik `thread_id`. Thread tanpa kernel diabaikan oleh runner."""
        try:
            await self._sandbox.end_session(thread_id)
        except SandboxError as error:
            logger.warning("Cannot stop the Python kernel of thread %s: %s", thread_id, error)
