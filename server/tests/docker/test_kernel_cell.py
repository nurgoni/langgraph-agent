"""Client sel `server/docker/sandbox/kernel_cell.py` (F49) dengan channel kernel palsu.

File itu berjalan di image sandbox, bukan package Python, jadi dimuat dari path-nya. Protokol
Jupyter asli (ipc, interrupt) dites di e2e Compose.
"""

import doctest
import importlib.util
import queue
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from agent_service.sandbox import kernels

KERNEL_CELL_FILE = Path(__file__).resolve().parents[2] / "docker" / "sandbox" / "kernel_cell.py"
MSG_ID = "cell-1"


def load_kernel_cell() -> ModuleType:
    spec = importlib.util.spec_from_file_location("kernel_cell", KERNEL_CELL_FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


kernel_cell = load_kernel_cell()


def message(kind: str, content: dict[str, Any], msg_id: str = MSG_ID) -> dict[str, Any]:
    return {"parent_header": {"msg_id": msg_id}, "msg_type": kind, "content": content}


IDLE = message("status", {"execution_state": "idle"})


@dataclass
class FakeClock:
    now: float = 0.0

    def __call__(self) -> float:
        return self.now


@dataclass
class FakeChannel:
    """Kernel palsu: pesan iopub dari daftar, waktu maju setiap kali antrean kosong."""

    messages: list[dict[str, Any]]
    clock: FakeClock = field(default_factory=FakeClock)
    after_interrupt: list[dict[str, Any]] = field(default_factory=list)
    interrupts: int = 0
    codes: list[str] = field(default_factory=list)

    def execute(self, code: str) -> str:
        self.codes.append(code)
        return MSG_ID

    def next_message(self, timeout_seconds: float) -> dict[str, Any]:
        if self.messages:
            return self.messages.pop(0)
        self.clock.now += timeout_seconds
        raise queue.Empty

    def interrupt(self) -> None:
        self.interrupts += 1
        self.messages.extend(self.after_interrupt)


def run(channel: FakeChannel, timeout: float = 10) -> dict[str, object]:
    run_cell: Callable[..., dict[str, object]] = kernel_cell.run_cell
    return run_cell(channel, "code", timeout, clock=channel.clock)


def test_streams_results_and_errors_are_collected_until_idle() -> None:
    channel = FakeChannel(
        [
            message("status", {"execution_state": "busy"}),
            message("stream", {"name": "stdout", "text": "a\n"}),
            message("stream", {"name": "stderr", "text": "warn\n"}),
            message("stream", {"name": "stdout", "text": "other cell\n"}, msg_id="old"),
            message("execute_result", {"data": {"text/plain": "42"}}),
            message("error", {"traceback": ["\x1b[31mZeroDivisionError\x1b[39m: division"]}),
            IDLE,
        ]
    )

    result = run(channel)

    assert result == {
        "stdout": "a\n42\n",
        "stderr": "warn\n",
        "error": "ZeroDivisionError: division",
        "timed_out": False,
        "unresponsive": False,
        "truncated": False,
    }
    assert channel.interrupts == 0


def test_timeout_interrupts_the_cell_and_keeps_the_kernel() -> None:
    interrupted = message("error", {"traceback": ["KeyboardInterrupt"]})
    channel = FakeChannel([], after_interrupt=[interrupted, IDLE])

    result = run(channel, timeout=2)

    assert channel.interrupts == 1
    assert (result["timed_out"], result["unresponsive"]) == (True, False)
    assert result["error"] == "KeyboardInterrupt"


def test_kernel_that_ignores_the_interrupt_is_unresponsive() -> None:
    channel = FakeChannel([])

    result = run(channel, timeout=2)

    assert channel.interrupts == 1
    assert (result["timed_out"], result["unresponsive"]) == (True, True)
    assert channel.clock.now >= 2 + kernel_cell.INTERRUPT_GRACE_SECONDS


def test_output_is_capped_per_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(kernel_cell, "OUTPUT_MAX_CHARS", 5)
    text = message("stream", {"name": "stdout", "text": "123"})
    channel = FakeChannel([text, text, text, IDLE])

    result = run(channel)

    assert (result["stdout"], result["truncated"]) == ("12312", True)


def test_wrong_arguments_print_usage() -> None:
    assert kernel_cell.main(["kernel_cell.py"]) == 2


def test_cell_client_and_runner_agree_on_paths_and_timeouts() -> None:
    """Runner menghitung batas waktu `docker exec` dari nilai yang sama dengan client sel."""
    assert kernel_cell.CONNECTION_FILE == kernels.KERNEL_CONNECTION_FILE
    assert kernel_cell.START_TIMEOUT_SECONDS == kernels.KERNEL_START_TIMEOUT_SECONDS
    assert kernel_cell.INTERRUPT_GRACE_SECONDS == kernels.KERNEL_INTERRUPT_GRACE_SECONDS
    dockerfile = (KERNEL_CELL_FILE.parents[1] / "sandbox.Dockerfile").read_text(encoding="utf-8")
    assert f"COPY sandbox/kernel_cell.py {kernels.KERNEL_CELL_SCRIPT}" in dockerfile


def test_doctests_of_the_cell_client_pass() -> None:
    """`server/docker/` tidak ada di `testpaths`, jadi doctest modul ini dijalankan di sini."""
    outcome = doctest.testmod(kernel_cell)

    assert (outcome.failed, outcome.attempted > 0) == (0, True)
