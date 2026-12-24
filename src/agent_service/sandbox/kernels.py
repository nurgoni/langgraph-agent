"""Kernel Python per thread (F49, FR-61, ADR 0007): satu container berumur panjang per sesi.

Hanya dipakai `sandbox-runner`. Setiap sesi (thread ID) punya satu container kernel dengan isolasi
yang sama seperti F37 (`container_spec`), berisi ipykernel yang mendengarkan di Unix socket.
Setiap sel:

1. salin seluruh workspace + isi sel ke `/workspace` container (keputusan user F49);
2. `docker exec` client sel (`kernel_cell.py` di image sandbox), yang menjalankan sel dan
   meng-interrupt-nya saat timeout;
3. salin file yang baru atau berubah keluar, seperti F37.

Kernel dihentikan saat idle melewati TTL, saat batas kernel aktif tercapai (yang paling lama idle
lebih dulu), saat sesinya diakhiri (thread dihapus), atau saat tidak merespons interrupt.
Kernel yang mati dibuat ulang, dan hasilnya ditandai `new_kernel`.
"""

import asyncio
import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Final

import httpx
from pydantic import BaseModel, ValidationError

from agent_service.sandbox.docker import (
    SCRIPT_FOLDER,
    WORKSPACE_DIR,
    ContainerLimits,
    DockerEngine,
    ExecOutput,
    changed_files,
    container_spec,
    decode_output,
)
from agent_service.sandbox.model import ExecutionRequest, ExecutionResult, Sandbox, SandboxError

logger = logging.getLogger(__name__)

KERNEL_LABEL: Final = "agent-service.kernel"
# Path dan nilai di bawah sama dengan `server/docker/sandbox/kernel_cell.py` (dijaga test).
KERNEL_CELL_SCRIPT: Final = "/opt/sandbox/kernel_cell.py"
KERNEL_CONNECTION_FILE: Final = "/tmp/kernel.json"
KERNEL_START_TIMEOUT_SECONDS: Final = 30
KERNEL_INTERRUPT_GRACE_SECONDS: Final = 5
KERNEL_COMMAND: Final = (
    "python",
    "-m",
    "ipykernel_launcher",
    "--transport=ipc",
    "--ip=/tmp/kernel",
    f"--IPKernelApp.connection_file={KERNEL_CONNECTION_FILE}",
    "--HistoryManager.enabled=False",
)
CELL_PATH: Final = f"{SCRIPT_FOLDER}/cell.py"
# Waktu tambahan untuk `docker exec` dan import jupyter_client di luar timeout sel.
CELL_OVERHEAD_SECONDS: Final = 10
DEFAULT_KERNEL_IDLE_TTL_SECONDS: Final = 900
DEFAULT_KERNEL_MAX_ACTIVE: Final = 4
SUCCESS_EXIT_CODE: Final = 0
ERROR_EXIT_CODE: Final = 1
KERNEL_STOPPED_TEXT: Final = (
    "The Python kernel stopped responding and was shut down. "
    "The next run starts a new kernel; files in the workspace are kept."
)
KERNEL_CRASHED_TEXT: Final = (
    "The Python kernel stopped unexpectedly (for example, it ran out of memory). "
    "The next run starts a new kernel; files in the workspace are kept."
)


@dataclass(frozen=True)
class KernelPolicy:
    """Umur dan jumlah kernel (keputusan user F49: 15 menit, maksimal 4)."""

    idle_ttl_seconds: float = DEFAULT_KERNEL_IDLE_TTL_SECONDS
    max_active: int = DEFAULT_KERNEL_MAX_ACTIVE


class CellReport(BaseModel):
    """Output JSON `kernel_cell.py` untuk satu sel."""

    stdout: str = ""
    stderr: str = ""
    error: str | None = None
    timed_out: bool = False
    unresponsive: bool = False
    truncated: bool = False


@dataclass
class _Kernel:
    """Satu container kernel. `users` menghitung eksekusi yang sedang memakai atau menunggunya."""

    container_id: str
    last_used: float
    users: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class KernelPool:
    """Peta sesi → container kernel, dengan TTL idle dan batas jumlah kernel aktif.

    Class karena memegang state yang berubah (peta kernel) dan dependency (engine Docker, image,
    batas). Satu instance per runner: state ada di memori, jadi runner harus satu replika
    (ADR 0007). Sel dalam satu sesi dijalankan berurutan (lock per kernel), sedangkan sesi yang
    berbeda berjalan paralel.
    """

    def __init__(
        self,
        engine: DockerEngine,
        image: str,
        limits: ContainerLimits | None = None,
        policy: KernelPolicy | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Inisialisasi pool kosong.

        Args:
            engine: Engine Docker yang dipakai bersama `DockerSandbox`.
            image: Image sandbox yang berisi ipykernel dan `kernel_cell.py`.
            limits: Batas sumber daya per kernel. Default: `ContainerLimits()`.
            policy: TTL idle dan batas kernel aktif. Default: `KernelPolicy()`.
            clock: Sumber waktu monotonik, bisa diganti di test.
        """
        self._engine = engine
        self._image = image
        self._limits = ContainerLimits() if limits is None else limits
        self._policy = KernelPolicy() if policy is None else policy
        self._clock = clock
        self._kernels: dict[str, _Kernel] = {}
        self._pool_lock = asyncio.Lock()

    @property
    def active_sessions(self) -> list[str]:
        """Sesi yang punya kernel, urut nama."""
        return sorted(self._kernels)

    async def execute(self, session_id: str, request: ExecutionRequest) -> ExecutionResult:
        """Jalankan sel Python di kernel milik `session_id`, membuat kernel baru jika perlu.

        Raises:
            SandboxError: Jika Docker gagal, atau semua kernel sedang dipakai.
        """
        try:
            kernel, is_new = await self._checkout(session_id)
        except httpx.HTTPError as error:
            raise SandboxError(f"Cannot start the Python kernel: {error}") from error
        try:
            async with kernel.lock:
                result = await self._run_cell(session_id, kernel, request)
        except httpx.HTTPError as error:
            raise SandboxError(f"The Python kernel failed: {error}") from error
        finally:
            kernel.users -= 1
            kernel.last_used = self._clock()
        return result.model_copy(update={"new_kernel": is_new})

    async def stop(self, session_id: str) -> None:
        """Hentikan kernel milik `session_id`. Sesi tanpa kernel diabaikan."""
        kernel = self._kernels.pop(session_id, None)
        if kernel is not None:
            logger.info("Stopping the Python kernel of session %s", session_id)
            await self._engine.remove(kernel.container_id)

    async def stop_idle(self) -> int:
        """Hentikan kernel yang idle melewati TTL.

        Returns:
            Jumlah kernel yang dihentikan.
        """
        async with self._pool_lock:
            return await self._stop_expired()

    async def remove_orphans(self) -> int:
        """Hapus container kernel sisa runner sebelumnya (dipanggil saat runner start).

        Returns:
            Jumlah container yang dihapus.
        """
        orphans = await self._engine.containers_with_label(KERNEL_LABEL)
        for container_id in orphans:
            await self._engine.remove(container_id)
        return len(orphans)

    async def aclose(self) -> None:
        """Hentikan semua kernel."""
        for session_id in list(self._kernels):
            await self.stop(session_id)

    async def _checkout(self, session_id: str) -> tuple[_Kernel, bool]:
        """Kernel sesi yang masih hidup, atau kernel baru. Menambah `users` kernel itu."""
        async with self._pool_lock:
            await self._stop_expired()
            kernel = self._kernels.get(session_id)
            is_new = kernel is None or not await self._is_alive(kernel)
            if kernel is None or is_new:
                await self.stop(session_id)
                await self._make_room()
                kernel = await self._start(session_id)
                self._kernels[session_id] = kernel
            kernel.users += 1
            kernel.last_used = self._clock()
            return kernel, is_new

    async def _is_alive(self, kernel: _Kernel) -> bool:
        """Kernel yang sedang dipakai pasti hidup; yang lain dicek ke Docker."""
        return kernel.users > 0 or await self._engine.is_running(kernel.container_id)

    async def _stop_expired(self) -> int:
        """Hentikan kernel idle yang melewati TTL. Dipanggil dengan `_pool_lock` dipegang."""
        now = self._clock()
        expired = [
            session_id
            for session_id, kernel in self._kernels.items()
            if kernel.users == 0 and now - kernel.last_used > self._policy.idle_ttl_seconds
        ]
        for session_id in expired:
            await self.stop(session_id)
        return len(expired)

    async def _make_room(self) -> None:
        """Hentikan kernel idle tertua sampai ada tempat untuk satu kernel baru.

        Raises:
            SandboxError: Jika semua kernel sedang dipakai.
        """
        while len(self._kernels) >= self._policy.max_active:
            idle = [item for item in self._kernels.items() if item[1].users == 0]
            if not idle:
                raise SandboxError(
                    f"All {self._policy.max_active} Python kernels are busy. Try again shortly."
                )
            oldest, _ = min(idle, key=lambda item: item[1].last_used)
            await self.stop(oldest)

    async def _start(self, session_id: str) -> _Kernel:
        """Buat dan jalankan container kernel. Container yang gagal start dihapus lagi."""
        spec = container_spec(
            self._image, KERNEL_COMMAND, self._limits, labels={KERNEL_LABEL: "1"}, init=True
        )
        container_id = await self._engine.create(spec)
        try:
            await self._engine.start(container_id)
        except httpx.HTTPError:
            await self._engine.remove(container_id)
            raise
        logger.info("Started a Python kernel for session %s", session_id)
        return _Kernel(container_id, self._clock())

    async def _run_cell(
        self, session_id: str, kernel: _Kernel, request: ExecutionRequest
    ) -> ExecutionResult:
        """Salin workspace dan sel ke container, jalankan, lalu kumpulkan hasil dan file."""
        container_id = kernel.container_id
        await self._engine.put_files(
            container_id, {**request.files, CELL_PATH: request.code.encode()}
        )
        try:
            output = await self._exec_cell(container_id, request.timeout_seconds)
        except TimeoutError:
            await self._discard(session_id, kernel)
            return ExecutionResult(exit_code=None, timed_out=True, stderr=KERNEL_STOPPED_TEXT)
        report = parse_cell_report(output)
        changed, files_truncated = await self._changed_files(container_id, request.files)
        if report is None:
            await self._discard(session_id, kernel)
            crash = f"{KERNEL_CRASHED_TEXT}\n{decode_output(output.stderr)}".strip()
            return ExecutionResult(exit_code=ERROR_EXIT_CODE, stderr=crash, files=changed)
        if report.unresponsive:
            await self._discard(session_id, kernel)
        return cell_result(report, changed, files_truncated)

    async def _exec_cell(self, container_id: str, timeout_seconds: int) -> ExecOutput:
        """Jalankan `kernel_cell.py`. Raises `TimeoutError` jika client sel sendiri macet."""
        command = [
            "python",
            KERNEL_CELL_SCRIPT,
            f"{WORKSPACE_DIR}/{CELL_PATH}",
            str(timeout_seconds),
        ]
        budget = (
            timeout_seconds
            + KERNEL_START_TIMEOUT_SECONDS
            + KERNEL_INTERRUPT_GRACE_SECONDS
            + CELL_OVERHEAD_SECONDS
        )
        async with asyncio.timeout(budget):
            return await self._engine.exec(container_id, command)

    async def _changed_files(
        self, container_id: str, before: Mapping[str, bytes]
    ) -> tuple[dict[str, bytes], bool]:
        """File yang baru atau berubah. Container yang sudah mati tidak punya file untuk diambil."""
        try:
            workspace = await self._engine.workspace_files(container_id)
        except httpx.HTTPStatusError:
            return {}, False
        return changed_files(before, workspace)

    async def _discard(self, session_id: str, kernel: _Kernel) -> None:
        """Hentikan kernel yang rusak, jika masih menjadi kernel sesi itu."""
        if self._kernels.get(session_id) is kernel:
            logger.warning("Discarding the Python kernel of session %s", session_id)
            await self.stop(session_id)


class KernelSandbox:
    """`Sandbox` runner: Python dengan `session_id` ke kernel, sisanya ke sandbox sekali pakai.

    Class karena menyusun dua sandbox yang dibuat dan ditutup oleh lifespan runner.

    >>> import asyncio
    >>> from agent_service.sandbox.fake import FakeSandbox
    >>> one_shot = FakeSandbox(lambda request: ExecutionResult(exit_code=0, stdout="once"))
    >>> sandbox = KernelSandbox(one_shot, kernels=None)
    >>> request = ExecutionRequest(language="shell", code="ls", session_id="t1")
    >>> asyncio.run(sandbox.execute(request)).stdout
    'once'
    """

    def __init__(self, one_shot: Sandbox, kernels: KernelPool | None) -> None:
        """Inisialisasi sandbox gabungan.

        Args:
            one_shot: Sandbox container sekali pakai (`DockerSandbox`).
            kernels: Pool kernel, atau `None` jika kernel dimatikan (semua sekali pakai).
        """
        self._one_shot = one_shot
        self._kernels = kernels

    async def execute(self, request: ExecutionRequest) -> ExecutionResult:
        """Jalankan di kernel sesi untuk Python bersesi, selain itu sekali pakai."""
        session_id = request.session_id
        if self._kernels is None or request.language != "python" or session_id is None:
            return await self._one_shot.execute(request)
        return await self._kernels.execute(session_id, request)

    async def end_session(self, session_id: str) -> None:
        """Hentikan kernel milik sesi, jika ada."""
        if self._kernels is not None:
            await self._kernels.stop(session_id)


def parse_cell_report(output: ExecOutput) -> CellReport | None:
    """Laporan sel dari output `kernel_cell.py`, atau `None` jika client sel gagal.

    >>> parse_cell_report(ExecOutput(0, b'{"stdout": "4\\\\n"}', b"")).stdout
    '4\\n'
    >>> parse_cell_report(ExecOutput(1, b"", b"Traceback ...")) is None
    True
    """
    if output.exit_code != SUCCESS_EXIT_CODE:
        return None
    try:
        return CellReport.model_validate_json(output.stdout)
    except ValidationError:
        return None


def cell_result(
    report: CellReport, files: dict[str, bytes], files_truncated: bool
) -> ExecutionResult:
    """Ubah laporan sel menjadi `ExecutionResult`. Error Python menjadi exit code 1.

    >>> cell_result(CellReport(error="ZeroDivisionError"), {}, False).exit_code
    1
    >>> cell_result(CellReport(timed_out=True), {}, False).exit_code is None
    True
    """
    stderr_parts = [part for part in (report.stderr, report.error) if part]
    if report.unresponsive:
        stderr_parts.append(KERNEL_STOPPED_TEXT)
    exit_code: int | None = SUCCESS_EXIT_CODE
    if report.timed_out:
        exit_code = None
    elif report.error is not None:
        exit_code = ERROR_EXIT_CODE
    return ExecutionResult(
        exit_code=exit_code,
        stdout=report.stdout,
        stderr="\n".join(stderr_parts),
        timed_out=report.timed_out,
        output_truncated=report.truncated or files_truncated,
        files=files,
    )
