"""`KernelPool` dan `KernelSandbox` terhadap Docker Engine API tiruan (F49, FR-61).

Kernel asli (variabel bertahan, interrupt, isolasi) dites di e2e Compose. Di sini dites siapa
yang mendapat container mana: reuse per sesi, TTL idle, batas kernel aktif, dan kernel rusak.
"""

import asyncio
import io
import json
import tarfile
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest

from agent_service.sandbox import kernels
from agent_service.sandbox.docker import LOG_HEADER, STDOUT_STREAM, DockerEngine, pack_files
from agent_service.sandbox.fake import FakeSandbox
from agent_service.sandbox.kernels import (
    CELL_PATH,
    KERNEL_COMMAND,
    KERNEL_CRASHED_TEXT,
    KERNEL_LABEL,
    KERNEL_STOPPED_TEXT,
    KernelPolicy,
    KernelPool,
    KernelSandbox,
)
from agent_service.sandbox.model import ExecutionRequest, ExecutionResult, SandboxError

TTL = 100.0


@dataclass
class FakeClock:
    now: float = 0.0

    def __call__(self) -> float:
        return self.now


@dataclass
class FakeContainer:
    spec: dict[str, Any]  # Any: JSON spesifikasi container
    running: bool = False
    uploads: list[dict[str, bytes]] = field(default_factory=list)


@dataclass
class FakeKernelDocker:
    """Docker tiruan: container kernel yang menjawab setiap `exec` dengan `report`."""

    report: dict[str, Any] = field(default_factory=lambda: {"stdout": "ok\n"})
    exec_exit_code: int = 0
    exec_hangs: bool = False
    workspace_after: dict[str, bytes] = field(default_factory=dict)
    containers: dict[str, FakeContainer] = field(default_factory=dict)
    removed: list[str] = field(default_factory=list)
    execs: list[tuple[str, list[str]]] = field(default_factory=list)
    leftovers: list[str] = field(default_factory=list)
    created: int = 0
    _exec_targets: dict[str, str] = field(default_factory=dict)

    async def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        parts = path.strip("/").split("/")
        if path == "/containers/create":
            self.created += 1
            container_id = f"k{self.created}"
            self.containers[container_id] = FakeContainer(json.loads(request.content))
            return httpx.Response(201, json={"Id": container_id})
        if path == "/containers/json":
            return httpx.Response(200, json=[{"Id": cid} for cid in self.leftovers])
        if parts[0] == "exec":
            return await self._exec(request, parts)
        return self._container(request, parts)

    def _container(self, request: httpx.Request, parts: list[str]) -> httpx.Response:
        container_id = parts[1]
        action = parts[2] if len(parts) > 2 else ""
        if request.method == "DELETE":
            self.removed.append(container_id)
            self.containers.pop(container_id, None)
            return httpx.Response(204)
        container = self.containers.get(container_id)
        if container is None:
            return httpx.Response(404, json={"message": "No such container"})
        if action == "start":
            container.running = True
            return httpx.Response(204)
        if action == "json":
            return httpx.Response(200, json={"State": {"Running": container.running}})
        if action == "archive" and request.method == "PUT":
            container.uploads.append(regular_files(request.content))
            return httpx.Response(200)
        if action == "archive":
            files = {f"workspace/{name}": body for name, body in self.workspace_after.items()}
            return httpx.Response(200, content=pack_files(files))
        if action == "exec":
            exec_id = f"e{len(self.execs) + 1}"
            self._exec_targets[exec_id] = container_id
            self.execs.append((container_id, json.loads(request.content)["Cmd"]))
            return httpx.Response(201, json={"Id": exec_id})
        return httpx.Response(204)

    async def _exec(self, request: httpx.Request, parts: list[str]) -> httpx.Response:
        if parts[2] == "json":
            return httpx.Response(200, json={"ExitCode": self.exec_exit_code})
        if self.exec_hangs:
            await asyncio.sleep(3600)
        body = json.dumps(self.report).encode() if self.exec_exit_code == 0 else b""
        return httpx.Response(200, content=LOG_HEADER.pack(STDOUT_STREAM, len(body)) + body)


def regular_files(archive: bytes) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r") as tar:
        for member in tar.getmembers():
            extracted = tar.extractfile(member) if member.isfile() else None
            if extracted is not None:
                files[member.name] = extracted.read()
    return files


def pool_for(
    docker: FakeKernelDocker, clock: FakeClock | None = None, max_active: int = 2
) -> KernelPool:
    client = httpx.AsyncClient(transport=httpx.MockTransport(docker.handle), base_url="http://d")
    policy = KernelPolicy(idle_ttl_seconds=TTL, max_active=max_active)
    return KernelPool(
        DockerEngine(client), "sandbox:test", policy=policy, clock=clock or FakeClock()
    )


def cell(code: str = "x = 1", files: dict[str, bytes] | None = None) -> ExecutionRequest:
    return ExecutionRequest(language="python", code=code, files=files or {}, session_id="ignored")


async def test_a_session_keeps_its_kernel_and_sessions_do_not_share() -> None:
    """Acceptance F49: thread yang sama memakai kernel yang sama, thread lain tidak."""
    docker = FakeKernelDocker()
    pool = pool_for(docker)

    first = await pool.execute("t1", cell("x = 1"))
    second = await pool.execute("t1", cell("print(x)"))
    other = await pool.execute("t2", cell("print(x)"))

    assert (first.new_kernel, second.new_kernel, other.new_kernel) == (True, False, True)
    assert [container for container, _ in docker.execs] == ["k1", "k1", "k2"]
    assert pool.active_sessions == ["t1", "t2"]


async def test_kernel_container_is_locked_down_and_runs_ipykernel() -> None:
    docker = FakeKernelDocker()

    await pool_for(docker).execute("t1", cell())

    spec = docker.containers["k1"].spec
    host = spec["HostConfig"]
    assert spec["Cmd"] == list(KERNEL_COMMAND)
    assert spec["Labels"] == {KERNEL_LABEL: "1"}
    assert (spec["NetworkDisabled"], spec["User"]) == (True, "10001:10001")
    assert (host["NetworkMode"], host["ReadonlyRootfs"], host["Init"]) == ("none", True, True)
    assert (host["CapDrop"], host["SecurityOpt"]) == (["ALL"], ["no-new-privileges"])
    assert (host["Memory"], host["PidsLimit"]) == (512 * 1024**2, 128)


async def test_workspace_and_cell_go_in_and_changed_files_come_out() -> None:
    docker = FakeKernelDocker(workspace_after={"data.csv": b"a", "chart.png": b"\x89PNG"})

    result = await pool_for(docker).execute("t1", cell("plot()", {"data.csv": b"a"}))

    assert docker.containers["k1"].uploads == [{"data.csv": b"a", CELL_PATH: b"plot()"}]
    [(_, command)] = docker.execs
    assert command[-2:] == [f"/workspace/{CELL_PATH}", "60"]
    assert (result.exit_code, result.stdout, result.files) == (0, "ok\n", {"chart.png": b"\x89PNG"})


async def test_python_errors_and_timeouts_become_failed_results() -> None:
    error = FakeKernelDocker(report={"stderr": "warn", "error": "ZeroDivisionError: x"})
    timeout = FakeKernelDocker(report={"error": "KeyboardInterrupt", "timed_out": True})

    failed = await pool_for(error).execute("t1", cell("1/0"))
    stopped = await pool_for(timeout).execute("t1", cell("while True: pass"))

    assert (failed.exit_code, failed.stderr) == (1, "warn\nZeroDivisionError: x")
    assert (stopped.exit_code, stopped.timed_out) == (None, True)
    assert timeout.removed == []


async def test_idle_kernel_past_the_ttl_is_replaced_and_announced() -> None:
    """Acceptance F49: kernel idle melewati TTL dihentikan, pemanggilan berikutnya diberi tahu."""
    clock = FakeClock()
    docker = FakeKernelDocker()
    pool = pool_for(docker, clock)
    await pool.execute("t1", cell())

    clock.now = TTL + 1
    after_ttl = await pool.execute("t1", cell())

    assert docker.removed == ["k1"]
    assert after_ttl.new_kernel is True
    assert [container for container, _ in docker.execs] == ["k1", "k2"]


async def test_stop_idle_only_stops_kernels_past_the_ttl() -> None:
    clock = FakeClock()
    docker = FakeKernelDocker()
    pool = pool_for(docker, clock)
    await pool.execute("old", cell())
    clock.now = TTL / 2
    await pool.execute("recent", cell())

    clock.now = TTL + 1
    stopped = await pool.stop_idle()

    assert (stopped, pool.active_sessions, docker.removed) == (1, ["recent"], ["k1"])


async def test_a_kernel_running_a_cell_never_expires() -> None:
    clock = FakeClock()
    docker = FakeKernelDocker(exec_hangs=True)
    pool = pool_for(docker, clock)
    running = asyncio.create_task(pool.execute("a", cell()))
    await asyncio.sleep(0.05)

    clock.now = TTL + 1
    stopped = await pool.stop_idle()

    running.cancel()
    assert (stopped, docker.removed) == (0, [])


async def test_the_longest_idle_kernel_makes_room_at_the_limit() -> None:
    clock = FakeClock()
    docker = FakeKernelDocker()
    pool = pool_for(docker, clock, max_active=2)
    for now, session in enumerate(["a", "b", "a"]):
        clock.now = float(now)
        await pool.execute(session, cell())

    clock.now = 3.0
    await pool.execute("c", cell())

    assert (pool.active_sessions, docker.removed) == (["a", "c"], ["k2"])


async def test_busy_kernels_are_never_evicted() -> None:
    docker = FakeKernelDocker(exec_hangs=True)
    pool = pool_for(docker, max_active=1)
    running = asyncio.create_task(pool.execute("a", cell()))
    await asyncio.sleep(0.05)

    with pytest.raises(SandboxError, match="busy"):
        await pool.execute("b", cell())

    running.cancel()
    assert docker.removed == []


async def test_cells_of_one_session_run_one_at_a_time_in_one_kernel() -> None:
    docker = FakeKernelDocker()
    pool = pool_for(docker)

    results = await asyncio.gather(*(pool.execute("t1", cell(str(n))) for n in range(3)))

    assert len(docker.containers) == 1
    assert [result.new_kernel for result in results].count(True) == 1


async def test_a_dead_kernel_is_replaced() -> None:
    docker = FakeKernelDocker()
    pool = pool_for(docker)
    await pool.execute("t1", cell())
    docker.containers["k1"].running = False

    replaced = await pool.execute("t1", cell())

    assert replaced.new_kernel is True
    assert docker.removed == ["k1"]


async def test_an_unresponsive_kernel_is_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    reported = FakeKernelDocker(report={"timed_out": True, "unresponsive": True})
    stuck = FakeKernelDocker(exec_hangs=True)
    for name in ("KERNEL_START_TIMEOUT_SECONDS", "KERNEL_INTERRUPT_GRACE_SECONDS"):
        monkeypatch.setattr(kernels, name, 0)
    monkeypatch.setattr(kernels, "CELL_OVERHEAD_SECONDS", 0)
    request = cell("while True: pass").model_copy(update={"timeout_seconds": 1})

    unresponsive = await pool_for(reported).execute("t1", request)
    hung = await pool_for(stuck).execute("t1", request)

    assert unresponsive.timed_out and KERNEL_STOPPED_TEXT in unresponsive.stderr
    assert (hung.timed_out, hung.stderr) == (True, KERNEL_STOPPED_TEXT)
    assert (reported.removed, stuck.removed) == (["k1"], ["k1"])


async def test_a_crashed_kernel_is_reported_and_stopped() -> None:
    docker = FakeKernelDocker(exec_exit_code=1)

    result = await pool_for(docker).execute("t1", cell("a = bytearray(10**10)"))

    assert result.exit_code == 1
    assert result.stderr.startswith(KERNEL_CRASHED_TEXT)
    assert docker.removed == ["k1"]


async def test_stop_and_leftover_cleanup_remove_kernel_containers() -> None:
    docker = FakeKernelDocker(leftovers=["old1", "old2"])
    pool = pool_for(docker)
    await pool.execute("t1", cell())

    await pool.stop("t1")
    await pool.stop("never-started")
    removed = await pool.remove_orphans()

    assert (removed, docker.removed) == (2, ["k1", "old1", "old2"])


async def test_docker_failures_are_sandbox_errors() -> None:
    async def broken(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"message": "boom"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(broken), base_url="http://d")
    with pytest.raises(SandboxError, match="Cannot start the Python kernel"):
        await KernelPool(DockerEngine(client), "sandbox:test").execute("t1", cell())


async def test_kernel_sandbox_sends_only_python_sessions_to_kernels() -> None:
    docker = FakeKernelDocker()
    one_shot = FakeSandbox(lambda request: ExecutionResult(exit_code=0, stdout="once"))
    sandbox = KernelSandbox(one_shot, pool_for(docker))
    requests = [
        ExecutionRequest(language="shell", code="ls", session_id="t1"),
        ExecutionRequest(language="python", code="1"),
        ExecutionRequest(language="python", code="1", session_id="t1"),
    ]

    outputs = [(await sandbox.execute(request)).stdout for request in requests]
    await sandbox.end_session("t1")

    assert outputs == ["once", "once", "ok\n"]
    assert docker.removed == ["k1"]
