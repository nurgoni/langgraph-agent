"""`DockerSandbox`: satu container Docker per eksekusi, lewat Docker Engine API (F37).

Hanya dipakai `sandbox-runner`, satu-satunya service yang me-mount `docker.sock`. Setiap eksekusi:

1. create container dari image sandbox: tanpa jaringan, rootfs read-only, user non-root, tanpa
   capability, batas memori/CPU/proses, `/workspace` berupa volume anonim, `/tmp` berupa tmpfs;
2. salin file workspace + skrip ke `/workspace` (arsip tar) sebelum container dijalankan;
3. start, tunggu sampai selesai atau timeout (lalu kill);
4. baca log stdout/stderr dan salin `/workspace` keluar, ambil file yang baru atau berubah;
5. hapus container beserta volumenya, apa pun hasilnya.

Operasi HTTP ke Docker ada di `DockerEngine`, supaya kernel per thread (`kernels.py`, F49)
memakai panggilan dan spesifikasi keamanan yang sama.
"""

import asyncio
import io
import json
import logging
import struct
import tarfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Final

import httpx

from agent_service.sandbox.model import (
    TRANSFER_MAX_BYTES,
    ExecutionRequest,
    ExecutionResult,
    Language,
    SandboxError,
)

logger = logging.getLogger(__name__)

DOCKER_BASE_URL: Final = "http://docker"
WORKSPACE_DIR: Final = "/workspace"
SCRIPT_FOLDER: Final = ".sandbox"
SCRIPT_NAMES: Final[Mapping[Language, str]] = {"python": "main.py", "shell": "main.sh"}
INTERPRETERS: Final[Mapping[Language, str]] = {"python": "python", "shell": "sh"}
# Sama dengan user di docker/sandbox.Dockerfile, pemilik `/workspace`.
SANDBOX_UID: Final = 10001
SANDBOX_USER: Final = f"{SANDBOX_UID}:{SANDBOX_UID}"
FILE_MODE: Final = 0o644
DIRECTORY_MODE: Final = 0o755
BYTES_PER_MEGABYTE: Final = 1024 * 1024
NANO_CPUS_PER_CPU: Final = 1_000_000_000
# Header frame log Docker: 1 byte stream, 3 byte kosong, 4 byte panjang (big-endian).
LOG_HEADER: Final = struct.Struct(">BxxxI")
STDOUT_STREAM: Final = 1
STDERR_STREAM: Final = 2
OUTPUT_MAX_BYTES: Final = 64 * 1024
HTTP_NOT_FOUND: Final = 404
REQUEST_TIMEOUT_SECONDS: Final = 30.0


@dataclass(frozen=True)
class ContainerLimits:
    """Batas sumber daya setiap container eksekusi (keputusan user F37)."""

    memory_megabytes: int = 512
    cpus: float = 1.0
    max_processes: int = 128
    tmp_megabytes: int = 64


@dataclass(frozen=True)
class ExecOutput:
    """Hasil satu `docker exec`: kode keluar dan output mentah."""

    exit_code: int | None
    stdout: bytes
    stderr: bytes


def container_spec(
    image: str,
    command: Sequence[str],
    limits: ContainerLimits,
    labels: Mapping[str, str] | None = None,
    init: bool = False,
) -> dict[str, Any]:  # Any: JSON Docker API
    """Spesifikasi container: tanpa jaringan, rootfs read-only, non-root, dengan batas.

    Args:
        image: Image sandbox.
        command: Perintah utama container.
        limits: Batas sumber daya.
        labels: Label Docker, misalnya penanda kernel (F49).
        init: Jalankan `docker-init` sebagai PID 1, untuk container berumur panjang yang
            prosesnya perlu di-reap.

    >>> spec = container_spec("img", ["python", "x.py"], ContainerLimits())
    >>> spec["HostConfig"]["NetworkMode"], spec["HostConfig"]["ReadonlyRootfs"]
    ('none', True)
    """
    return {
        "Image": image,
        "Cmd": list(command),
        "User": SANDBOX_USER,
        "WorkingDir": WORKSPACE_DIR,
        "NetworkDisabled": True,
        "Volumes": {WORKSPACE_DIR: {}},
        "Labels": dict(labels or {}),
        "HostConfig": {
            "NetworkMode": "none",
            "ReadonlyRootfs": True,
            "Init": init,
            "Memory": limits.memory_megabytes * BYTES_PER_MEGABYTE,
            "MemorySwap": limits.memory_megabytes * BYTES_PER_MEGABYTE,
            "NanoCpus": int(limits.cpus * NANO_CPUS_PER_CPU),
            "PidsLimit": limits.max_processes,
            "CapDrop": ["ALL"],
            "SecurityOpt": ["no-new-privileges"],
            "Tmpfs": {"/tmp": f"size={limits.tmp_megabytes}m"},
        },
    }


class DockerEngine:
    """Panggilan Docker Engine API yang dipakai sandbox: container, arsip, log, dan exec.

    Class karena memegang satu client HTTP ke Docker yang dipakai ulang dan ditutup lewat
    `aclose`. Error HTTP dibiarkan naik sebagai `httpx.HTTPError`; pemanggil yang mengubahnya
    menjadi `SandboxError`.
    """

    def __init__(self, client: httpx.AsyncClient) -> None:
        """Inisialisasi engine.

        Args:
            client: Client ke Docker Engine API, misalnya lewat `unix_socket_client`.
        """
        self._client = client

    async def aclose(self) -> None:
        """Tutup client HTTP ke Docker."""
        await self._client.aclose()

    async def create(self, spec: Mapping[str, Any]) -> str:  # Any: JSON Docker API
        """Buat container dan kembalikan ID-nya.

        Raises:
            SandboxError: Jika image tidak ada.
        """
        response = await self._client.post("/containers/create", json=dict(spec))
        if response.status_code == HTTP_NOT_FOUND:
            raise SandboxError(f"Sandbox image {spec['Image']!r} is not available")
        response.raise_for_status()
        return str(response.json()["Id"])

    async def start(self, container_id: str) -> None:
        """Jalankan container yang sudah dibuat."""
        (await self._client.post(f"/containers/{container_id}/start")).raise_for_status()

    async def put_files(self, container_id: str, files: Mapping[str, bytes]) -> None:
        """Salin `files` (path relatif) ke `/workspace` container, berjalan atau belum."""
        response = await self._client.put(
            f"/containers/{container_id}/archive",
            params={"path": WORKSPACE_DIR},
            content=pack_files(files),
            headers={"Content-Type": "application/x-tar"},
        )
        response.raise_for_status()

    async def workspace_files(self, container_id: str) -> dict[str, bytes]:
        """Isi `/workspace` container (tanpa folder skrip)."""
        response = await self._client.get(
            f"/containers/{container_id}/archive", params={"path": WORKSPACE_DIR}
        )
        response.raise_for_status()
        return unpack_files(response.content)

    async def wait(self, container_id: str, timeout_seconds: float) -> int | None:
        """Tunggu container selesai dan kembalikan kode keluarnya, atau `None` saat timeout.

        Saat timeout, container di-kill.
        """
        try:
            async with asyncio.timeout(timeout_seconds):
                response = await self._client.post(
                    f"/containers/{container_id}/wait", timeout=httpx.Timeout(None)
                )
        except TimeoutError:
            logger.info("Sandbox %s timed out after %ss", container_id[:12], timeout_seconds)
            await self._client.post(f"/containers/{container_id}/kill")
            return None
        response.raise_for_status()
        return int(response.json()["StatusCode"])

    async def logs(self, container_id: str) -> tuple[bytes, bytes]:
        """Stdout dan stderr container, mentah."""
        response = await self._client.get(
            f"/containers/{container_id}/logs", params={"stdout": "1", "stderr": "1"}
        )
        response.raise_for_status()
        return demux_logs(response.content)

    async def exec(self, container_id: str, command: Sequence[str]) -> ExecOutput:
        """Jalankan `command` di container yang sedang berjalan, lalu tunggu sampai selesai.

        Dipakai untuk mengirim sel ke kernel (F49). Pemanggil membatasi waktunya dengan
        `asyncio.timeout`.
        """
        created = await self._client.post(
            f"/containers/{container_id}/exec",
            json={
                "Cmd": list(command),
                "AttachStdout": True,
                "AttachStderr": True,
                "User": SANDBOX_USER,
                "WorkingDir": WORKSPACE_DIR,
            },
        )
        created.raise_for_status()
        exec_id = created.json()["Id"]
        started = await self._client.post(
            f"/exec/{exec_id}/start",
            json={"Detach": False, "Tty": False},
            timeout=httpx.Timeout(None),
        )
        started.raise_for_status()
        stdout, stderr = demux_logs(started.content)
        inspected = await self._client.get(f"/exec/{exec_id}/json")
        inspected.raise_for_status()
        exit_code = inspected.json().get("ExitCode")
        return ExecOutput(None if exit_code is None else int(exit_code), stdout, stderr)

    async def is_running(self, container_id: str) -> bool:
        """Cek apakah container masih berjalan. Container yang sudah hilang dianggap mati."""
        response = await self._client.get(f"/containers/{container_id}/json")
        if response.status_code == HTTP_NOT_FOUND:
            return False
        response.raise_for_status()
        return bool(response.json()["State"]["Running"])

    async def containers_with_label(self, label: str) -> list[str]:
        """ID semua container (berjalan atau tidak) yang punya label `label`."""
        filters = json.dumps({"label": [label]})
        response = await self._client.get(
            "/containers/json", params={"all": "1", "filters": filters}
        )
        response.raise_for_status()
        return [str(container["Id"]) for container in response.json()]

    async def remove(self, container_id: str) -> None:
        """Hapus container beserta volume `/workspace`. Kegagalan hanya dicatat di log."""
        try:
            response = await self._client.delete(
                f"/containers/{container_id}", params={"force": "1", "v": "1"}
            )
            response.raise_for_status()
        except httpx.HTTPError:
            logger.exception("Cannot remove sandbox container %s", container_id[:12])


class DockerSandbox:
    """`Sandbox` yang menjalankan kode di container Docker sekali pakai.

    Class karena memegang engine Docker, image, dan batas sumber daya. Tidak punya sesi:
    `end_session` tidak melakukan apa pun (kernel per thread ada di `KernelSandbox`).
    """

    def __init__(
        self, engine: DockerEngine, image: str, limits: ContainerLimits | None = None
    ) -> None:
        """Inisialisasi sandbox.

        Args:
            engine: Engine Docker yang dipakai bersama.
            image: Image sandbox (Python + pandas + numpy + matplotlib, user non-root).
            limits: Batas sumber daya. Default: `ContainerLimits()`.
        """
        self._engine = engine
        self._image = image
        self._limits = ContainerLimits() if limits is None else limits

    async def execute(self, request: ExecutionRequest) -> ExecutionResult:
        """Jalankan kode di container baru. Lihat `Sandbox.execute`."""
        script = f"{WORKSPACE_DIR}/{SCRIPT_FOLDER}/{SCRIPT_NAMES[request.language]}"
        spec = container_spec(self._image, [INTERPRETERS[request.language], script], self._limits)
        try:
            container_id = await self._engine.create(spec)
        except httpx.HTTPError as error:
            raise SandboxError(f"Cannot create the sandbox container: {error}") from error
        try:
            return await self._run(container_id, request)
        except httpx.HTTPError as error:
            raise SandboxError(f"The sandbox failed: {error}") from error
        finally:
            await self._engine.remove(container_id)

    async def end_session(self, session_id: str) -> None:
        """Tidak ada sesi di sandbox sekali pakai. Lihat `Sandbox.end_session`."""

    async def _run(self, container_id: str, request: ExecutionRequest) -> ExecutionResult:
        """Salin file masuk, jalankan sampai selesai atau timeout, lalu kumpulkan hasilnya."""
        script = {f"{SCRIPT_FOLDER}/{SCRIPT_NAMES[request.language]}": request.code.encode()}
        await self._engine.put_files(container_id, {**request.files, **script})
        await self._engine.start(container_id)
        exit_code = await self._engine.wait(container_id, request.timeout_seconds)
        stdout, stderr = await self._engine.logs(container_id)
        workspace = await self._engine.workspace_files(container_id)
        changed, files_truncated = changed_files(request.files, workspace)
        return ExecutionResult(
            exit_code=exit_code,
            stdout=decode_output(stdout),
            stderr=decode_output(stderr),
            timed_out=exit_code is None,
            output_truncated=output_too_long(stdout, stderr) or files_truncated,
            files=changed,
        )


def unix_socket_client(socket_path: str) -> httpx.AsyncClient:
    """Client Docker Engine API lewat Unix socket (`/var/run/docker.sock`)."""
    transport = httpx.AsyncHTTPTransport(uds=socket_path)
    return httpx.AsyncClient(
        transport=transport, base_url=DOCKER_BASE_URL, timeout=REQUEST_TIMEOUT_SECONDS
    )


def pack_files(files: Mapping[str, bytes]) -> bytes:
    """Arsip tar berisi `files` (path relatif), dimiliki user sandbox.

    >>> sorted(unpack_files(pack_files({"a.txt": b"1", "d/b.txt": b"2"}), root=""))
    ['a.txt', 'd/b.txt']
    """
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for directory in _parent_directories(files):
            archive.addfile(_tar_entry(directory, tarfile.DIRTYPE, DIRECTORY_MODE, 0))
        for path, content in files.items():
            entry = _tar_entry(path, tarfile.REGTYPE, FILE_MODE, len(content))
            archive.addfile(entry, io.BytesIO(content))
    return buffer.getvalue()


def unpack_files(archive: bytes, root: str = "workspace") -> dict[str, bytes]:
    """File biasa dari arsip tar `GET /archive`, dengan path relatif terhadap `root`.

    Entri selain file biasa (symlink, device), path yang keluar dari `root`, dan folder skrip
    dilewati, supaya isi container tidak bisa menulis di luar workspace.

    >>> archive = pack_files({"workspace/a.csv": b"x", "workspace/.sandbox/main.py": b"y"})
    >>> unpack_files(archive)
    {'a.csv': b'x'}
    """
    files: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r") as tar:
        for member in tar.getmembers():
            path = _relative_path(member.name, root)
            if path is None or not member.isfile():
                continue
            extracted = tar.extractfile(member)
            if extracted is not None:
                files[path] = extracted.read()
    return files


def changed_files(
    before: Mapping[str, bytes], after: Mapping[str, bytes]
) -> tuple[dict[str, bytes], bool]:
    """File yang baru atau isinya berubah, dibatasi total `TRANSFER_MAX_BYTES`.

    >>> changed_files({"a": b"1", "b": b"2"}, {"a": b"1", "b": b"3", "c": b"4"})
    ({'b': b'3', 'c': b'4'}, False)
    """
    changed: dict[str, bytes] = {}
    total = 0
    for path, content in sorted(after.items()):
        if before.get(path) == content:
            continue
        total += len(content)
        if total > TRANSFER_MAX_BYTES:
            return changed, True
        changed[path] = content
    return changed, False


def demux_logs(raw: bytes) -> tuple[bytes, bytes]:
    """Pisahkan frame log Docker (tanpa TTY) menjadi stdout dan stderr.

    >>> out = LOG_HEADER.pack(STDOUT_STREAM, 2) + b"hi"
    >>> demux_logs(out + LOG_HEADER.pack(STDERR_STREAM, 1) + b"!")
    (b'hi', b'!')
    """
    stdout = bytearray()
    stderr = bytearray()
    offset = 0
    while offset + LOG_HEADER.size <= len(raw):
        stream, size = LOG_HEADER.unpack_from(raw, offset)
        offset += LOG_HEADER.size
        payload = raw[offset : offset + size]
        offset += size
        target = stderr if stream == STDERR_STREAM else stdout
        target.extend(payload)
    return bytes(stdout), bytes(stderr)


def decode_output(output: bytes) -> str:
    """Output proses sebagai teks, dipotong ke `OUTPUT_MAX_BYTES`.

    >>> decode_output(b"ok\\n")
    'ok\\n'
    """
    return output[:OUTPUT_MAX_BYTES].decode("utf-8", errors="replace")


def output_too_long(*outputs: bytes) -> bool:
    """Cek apakah salah satu output melewati `OUTPUT_MAX_BYTES`.

    >>> output_too_long(b"x", b"y" * (OUTPUT_MAX_BYTES + 1))
    True
    """
    return any(len(output) > OUTPUT_MAX_BYTES for output in outputs)


def _relative_path(name: str, root: str) -> str | None:
    """Path relatif terhadap `root`, atau `None` untuk path di luar workspace atau folder skrip."""
    parts = PurePosixPath(name).parts
    if root:
        if not parts or parts[0] != root:
            return None
        parts = parts[1:]
    if not parts or ".." in parts or parts[0] in ("/", SCRIPT_FOLDER):
        return None
    return "/".join(parts)


def _parent_directories(files: Mapping[str, bytes]) -> list[str]:
    """Semua folder induk dari path file, urut dari yang terdangkal."""
    directories: set[str] = set()
    for path in files:
        for parent in PurePosixPath(path).parents:
            if str(parent) != ".":
                directories.add(str(parent))
    return sorted(directories, key=lambda directory: (directory.count("/"), directory))


def _tar_entry(name: str, kind: bytes, mode: int, size: int) -> tarfile.TarInfo:
    """Entri tar milik user sandbox, supaya bisa ditulis ulang oleh kode di container."""
    entry = tarfile.TarInfo(name)
    entry.type = kind
    entry.mode = mode
    entry.size = size
    entry.uid = SANDBOX_UID
    entry.gid = SANDBOX_UID
    return entry
