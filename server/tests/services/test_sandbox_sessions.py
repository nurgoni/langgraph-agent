"""Menghapus thread juga mengakhiri kernel Python thread itu (F49, FR-61)."""

import logging
from collections.abc import AsyncIterator

import pytest
from agent_api.core.settings import ServerSettings
from agent_api.main import create_app
from agent_api.services.sandbox_sessions import SandboxSessionCleanup
from httpx import ASGITransport, AsyncClient

from agent_service.agents.chatbot import ChatbotAgent
from agent_service.memory.users import UserRecord
from agent_service.sandbox.fake import FakeSandbox
from agent_service.sandbox.model import ExecutionResult, SandboxError

UNREACHABLE_RUNNER = "http://127.0.0.1:9"
RUNNER_TOKEN = "runner-token-with-at-least-32-characters"


class FailingSandbox(FakeSandbox):
    async def end_session(self, session_id: str) -> None:
        raise SandboxError("Cannot reach the sandbox runner")


def no_result(request: object) -> ExecutionResult:
    return ExecutionResult(exit_code=0)


async def test_cleanup_ends_the_session_of_the_thread() -> None:
    sandbox = FakeSandbox(no_result)

    await SandboxSessionCleanup(sandbox).delete_thread_data("thread-1")

    assert sandbox.ended_sessions == ["thread-1"]


async def test_unreachable_runner_does_not_block_thread_deletion(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        await SandboxSessionCleanup(FailingSandbox(no_result)).delete_thread_data("thread-1")

    assert "Cannot stop the Python kernel of thread thread-1" in caplog.text


@pytest.fixture
async def sandbox_client(database_url: str) -> AsyncIterator[AsyncClient]:
    """App dengan `SANDBOX_URL` ke port yang tertutup, jadi setiap panggilan runner gagal."""
    settings = ServerSettings(
        _env_file=None,
        use_fake_model=True,
        database_url=database_url,
        sandbox_url=UNREACHABLE_RUNNER,
        sandbox_token=RUNNER_TOKEN,
    )
    app = create_app(settings, agents=[ChatbotAgent()])
    async with app.router.lifespan_context(app):
        owner = UserRecord(user_id="owner", username="owner", password_hash="", role="user")
        token = app.state.container.authenticator.issue_token(owner).access_token
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        headers = {"Authorization": f"Bearer {token}"}
        async with AsyncClient(
            transport=transport, base_url="http://test", headers=headers
        ) as client:
            yield client


async def test_deleting_a_thread_asks_the_runner_to_stop_its_kernel(
    sandbox_client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    body = {"message": "hi", "thread_id": "kernel-thread"}
    started = await sandbox_client.post("/chatbot/invoke", json=body)
    assert started.status_code == 200, started.text

    with caplog.at_level(logging.WARNING):
        deleted = await sandbox_client.delete("/chatbot/threads/kernel-thread")

    assert deleted.status_code == 204
    assert "Cannot stop the Python kernel of thread kernel-thread" in caplog.text
