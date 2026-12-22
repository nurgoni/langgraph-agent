import pytest
from agent_api.core.settings import ServerSettings
from agent_api.providers.sandbox import (
    SANDBOX_NONE,
    SANDBOX_REMOTE,
    sandbox_provider_key,
    sandbox_registry,
)

from agent_service.sandbox.remote import RemoteSandbox

RUNNER_URL = "http://sandbox-runner:8080"


def make_settings(test_jwt_secret: str, sandbox_url: str | None = None) -> ServerSettings:
    return ServerSettings(
        _env_file=None,
        use_fake_model=True,
        jwt_secret=test_jwt_secret,
        sandbox_url=sandbox_url,
        sandbox_token=None if sandbox_url is None else "runner-token",
    )


def test_key_follows_the_sandbox_url(test_jwt_secret: str) -> None:
    assert sandbox_provider_key(make_settings(test_jwt_secret)) == SANDBOX_NONE
    assert sandbox_provider_key(make_settings(test_jwt_secret, RUNNER_URL)) == SANDBOX_REMOTE


async def test_remote_opens_a_runner_client(test_jwt_secret: str) -> None:
    settings = make_settings(test_jwt_secret, RUNNER_URL)

    async with sandbox_registry().resolve(SANDBOX_REMOTE, settings) as sandbox:
        assert isinstance(sandbox, RemoteSandbox)


async def test_none_yields_no_sandbox(test_jwt_secret: str) -> None:
    settings = make_settings(test_jwt_secret)

    async with sandbox_registry().resolve(SANDBOX_NONE, settings) as sandbox:
        assert sandbox is None


async def test_remote_without_url_is_rejected(test_jwt_secret: str) -> None:
    context = sandbox_registry().resolve(SANDBOX_REMOTE, make_settings(test_jwt_secret))

    with pytest.raises(ValueError, match="SANDBOX_URL"):
        async with context:
            pass
