"""Konfigurasi `sandbox-runner` dari env (F37, kernel per thread F49)."""

from typing import Final

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from agent_service.core.constants import (
    DEFAULT_HOST,
    DEFAULT_LOG_LEVEL,
    DEFAULT_PORT,
    ENV_FILE,
    ENV_FILE_ENCODING,
    MAX_SANDBOX_TIMEOUT_SECONDS,
    LogLevel,
)
from agent_service.sandbox.kernels import DEFAULT_KERNEL_IDLE_TTL_SECONDS, DEFAULT_KERNEL_MAX_ACTIVE

DEFAULT_SANDBOX_IMAGE: Final = "agent-service-sandbox:local"
DEFAULT_DOCKER_SOCKET: Final = "/var/run/docker.sock"
MIN_TOKEN_LENGTH: Final = 32


class SandboxRunnerSettings(BaseSettings):
    """Konfigurasi runner. Satu field = satu env var (nama field dalam huruf besar).

    >>> settings = SandboxRunnerSettings(_env_file=None, sandbox_token="t" * 32)
    >>> settings.sandbox_image, settings.docker_socket
    ('agent-service-sandbox:local', '/var/run/docker.sock')
    >>> settings.kernel_idle_ttl_seconds, settings.kernel_max_active
    (900, 4)
    """

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding=ENV_FILE_ENCODING,
        env_ignore_empty=True,
        extra="ignore",
    )

    sandbox_token: SecretStr = Field(min_length=MIN_TOKEN_LENGTH)
    sandbox_image: str = DEFAULT_SANDBOX_IMAGE
    docker_socket: str = DEFAULT_DOCKER_SOCKET
    sandbox_max_timeout_seconds: int = Field(default=MAX_SANDBOX_TIMEOUT_SECONDS, ge=1)
    # Kernel Python per thread (F49): umur idle dan jumlah kernel aktif.
    kernel_idle_ttl_seconds: int = Field(default=DEFAULT_KERNEL_IDLE_TTL_SECONDS, ge=1)
    kernel_max_active: int = Field(default=DEFAULT_KERNEL_MAX_ACTIVE, ge=1)
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    log_level: LogLevel = DEFAULT_LOG_LEVEL
