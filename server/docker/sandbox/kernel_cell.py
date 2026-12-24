"""Client sel kernel (F49): jalankan satu sel di kernel Python container ini, lalu cetak hasilnya.

Dijalankan `sandbox-runner` lewat `docker exec` di container kernel, jadi berjalan di image
sandbox, bukan di proses service (NFR-10). Kernel (ipykernel) mendengarkan di Unix socket
(`transport=ipc`) karena container tanpa jaringan.

    python /opt/sandbox/kernel_cell.py /workspace/.sandbox/cell.py 60

Output: satu objek JSON di stdout dengan kunci `stdout`, `stderr`, `error`, `timed_out`,
`unresponsive`, dan `truncated`. Saat timeout, sel di-interrupt lewat control channel; jika
kernel tidak kembali idle dalam `INTERRUPT_GRACE_SECONDS`, `unresponsive` bernilai true dan runner
menghentikan container-nya.

Level modul hanya meng-import stdlib, supaya `run_cell` bisa dites tanpa `jupyter_client`.
Konstanta yang juga dipakai runner disamakan dengan `agent_service.sandbox.kernels` oleh test.
"""

import json
import queue
import re
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Final, Protocol

CONNECTION_FILE: Final = "/tmp/kernel.json"
START_TIMEOUT_SECONDS: Final = 30
INTERRUPT_GRACE_SECONDS: Final = 5
POLL_SECONDS: Final = 0.5
OUTPUT_MAX_CHARS: Final = 64 * 1024
ANSI_ESCAPE: Final = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
EXPECTED_ARGUMENTS: Final = 3

type Message = Mapping[str, Any]  # Any: pesan protokol Jupyter (JSON)


class KernelChannel(Protocol):
    """Bagian client Jupyter yang dipakai `run_cell`."""

    def execute(self, code: str) -> str:
        """Kirim sel dan kembalikan `msg_id`-nya."""
        ...

    def next_message(self, timeout_seconds: float) -> Message:
        """Pesan iopub berikutnya. Raises `queue.Empty` jika tidak ada sampai timeout."""
        ...

    def interrupt(self) -> None:
        """Minta kernel menghentikan sel yang sedang berjalan."""
        ...


class CellOutput:
    """Kumpulan output satu sel dari pesan iopub, dibatasi `OUTPUT_MAX_CHARS` per stream.

    >>> output = CellOutput("m1")
    >>> output.feed({"parent_header": {"msg_id": "m1"}, "msg_type": "stream",
    ...              "content": {"name": "stdout", "text": "hi\\n"}})
    False
    >>> output.feed({"parent_header": {"msg_id": "m1"}, "msg_type": "status",
    ...              "content": {"execution_state": "idle"}})
    True
    >>> output.result(timed_out=False, unresponsive=False)["stdout"]
    'hi\\n'
    """

    def __init__(self, msg_id: str) -> None:
        """Inisialisasi pengumpul untuk sel `msg_id`."""
        self._msg_id = msg_id
        self._streams: dict[str, list[str]] = {"stdout": [], "stderr": []}
        self._sizes: dict[str, int] = {"stdout": 0, "stderr": 0}
        self._error: str | None = None
        self._truncated = False

    def feed(self, message: Message) -> bool:
        """Catat satu pesan iopub. Pesan sel lain diabaikan.

        Returns:
            True jika sel sudah selesai (kernel kembali idle).
        """
        if message.get("parent_header", {}).get("msg_id") != self._msg_id:
            return False
        kind = message.get("msg_type")
        content = message.get("content", {})
        if kind == "stream":
            stream = "stderr" if content.get("name") == "stderr" else "stdout"
            self._append(stream, content.get("text", ""))
        elif kind in ("execute_result", "display_data"):
            self._append("stdout", content.get("data", {}).get("text/plain", "") + "\n")
        elif kind == "error":
            self._error = strip_ansi("\n".join(content.get("traceback", [])))
        return kind == "status" and content.get("execution_state") == "idle"

    def result(self, timed_out: bool, unresponsive: bool) -> dict[str, object]:
        """Hasil sel sebagai objek JSON."""
        return {
            "stdout": "".join(self._streams["stdout"]),
            "stderr": "".join(self._streams["stderr"]),
            "error": self._error,
            "timed_out": timed_out,
            "unresponsive": unresponsive,
            "truncated": self._truncated,
        }

    def _append(self, stream: str, text: str) -> None:
        """Tambahkan teks ke stream sampai batas, sisanya dibuang."""
        room = OUTPUT_MAX_CHARS - self._sizes[stream]
        if len(text) > room:
            text = text[: max(room, 0)]
            self._truncated = True
        self._streams[stream].append(text)
        self._sizes[stream] += len(text)


def run_cell(
    channel: KernelChannel,
    code: str,
    timeout_seconds: float,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, object]:
    """Jalankan satu sel, interrupt saat timeout, dan kumpulkan output-nya.

    Args:
        channel: Koneksi ke kernel.
        code: Isi sel.
        timeout_seconds: Batas waktu sel.
        clock: Sumber waktu monotonik, bisa diganti di test.

    Returns:
        Hasil sel (lihat `CellOutput.result`).
    """
    output = CellOutput(channel.execute(code))
    deadline = clock() + timeout_seconds
    interrupted = False
    while True:
        remaining = deadline - clock()
        if remaining <= 0 and interrupted:
            return output.result(timed_out=True, unresponsive=True)
        if remaining <= 0:
            channel.interrupt()
            interrupted = True
            deadline = clock() + INTERRUPT_GRACE_SECONDS
            continue
        try:
            message = channel.next_message(min(remaining, POLL_SECONDS))
        except queue.Empty:
            continue
        if output.feed(message):
            return output.result(timed_out=interrupted, unresponsive=False)


def strip_ansi(text: str) -> str:
    r"""Buang kode warna ANSI dari traceback IPython.

    >>> strip_ansi("\x1b[31mZeroDivisionError\x1b[39m: division by zero")
    'ZeroDivisionError: division by zero'
    """
    return ANSI_ESCAPE.sub("", text)


class JupyterChannel:
    """`KernelChannel` di atas `jupyter_client.BlockingKernelClient` (hanya di image sandbox)."""

    def __init__(self, connection_file: str, start_timeout_seconds: float) -> None:
        """Tunggu connection file kernel, lalu buka channel.

        Raises:
            TimeoutError: Jika kernel tidak siap dalam `start_timeout_seconds`.
        """
        from jupyter_client import BlockingKernelClient  # hanya ada di image sandbox

        deadline = time.monotonic() + start_timeout_seconds
        while not Path(connection_file).exists():
            if time.monotonic() > deadline:
                raise TimeoutError("The Python kernel did not start in time")
            time.sleep(POLL_SECONDS / 5)
        self._client = BlockingKernelClient(connection_file=connection_file)
        self._client.load_connection_file()
        self._client.start_channels()
        self._client.wait_for_ready(timeout=max(deadline - time.monotonic(), POLL_SECONDS))

    def execute(self, code: str) -> str:
        """Kirim sel tanpa riwayat dan tanpa stdin."""
        return self._client.execute(code, store_history=False, allow_stdin=False)

    def next_message(self, timeout_seconds: float) -> Message:
        """Pesan iopub berikutnya."""
        return self._client.get_iopub_msg(timeout=timeout_seconds)

    def interrupt(self) -> None:
        """Kirim `interrupt_request` lewat control channel (tanpa sinyal antar proses)."""
        self._client.control_channel.send(self._client.session.msg("interrupt_request", {}))


def main(argv: list[str]) -> int:
    """Entrypoint: `kernel_cell.py <file sel> <timeout detik>`."""
    if len(argv) != EXPECTED_ARGUMENTS:
        print("usage: kernel_cell.py <cell file> <timeout seconds>", file=sys.stderr)
        return 2
    code = Path(argv[1]).read_text(encoding="utf-8")
    channel = JupyterChannel(CONNECTION_FILE, START_TIMEOUT_SECONDS)
    print(json.dumps(run_cell(channel, code, float(argv[2]))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
