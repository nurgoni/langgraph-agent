""" """

from pathlib import Path
from typing import Annotated, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import NoDecode

from agent_service.core.constants import (
    DEFAULT_ARTIFACT_DIR,
    DEFAULT_ARTIFACT_MAX_BYTES,
    DEFAULT_DATA_SOURCES_FILE,
    DEFAULT_HOST,
    DEFAULT_JWT_TTL_SECONDS,
    DEFAULT_PORT,
    DEFAULT_PROFILE_EXACT_MAX_ROWS,
    DEFAULT_SANDBOX_TIMEOUT_SECONDS,
    DEFAULT_SQL_MAX_ROWS,
    DEFAULT_SQL_TIMEOUT_SECONDS,
    MAX_PORT,
    MAX_SANDBOX_TIMEOUT_SECONDS,
    MAX_SQL_MAX_ROWS,
    MAX_SQL_TIMEOUT_SECONDS,
    MIN_ARTIFACT_MAX_BYTES,
    MIN_JWT_SECRET_LENGTH,
    MIN_JWT_TTL_SECONDS,
    MIN_PORT,
    MIN_PROFILE_EXACT_MAX_ROWS,
    MIN_SANDBOX_TIMEOUT_SECONDS,
    MIN_SQL_MAX_ROWS,
    MIN_SQL_TIMEOUT_SECONDS,
)
from agent_service.core.settings import Settings, split_comma_list


class ServerSettings(Settings):
    """Konfigurasi server. Satu field = satu env var, sama seperti `Settings`.

    Raises:
        pydantic.ValidationError: Jika `JWT_SECRET` kosong atau terlalu pendek, `SANDBOX_URL`
            terisi tanpa `SANDBOX_TOKEN`, atau nilai env tidak valid, ditambah aturan `Settings`.
    """

    # HTTP. kosong berarti tidak ada origin browser lain yang diizinkan (FR-34).
    host: str = DEFAULT_HOST
    port: int = Field(default=DEFAULT_PORT, ge=MIN_PORT, le=MAX_PORT)
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)

    # Wajib (keputusan user): tidak ada mode tanpa auth. Dipakai menandatangani access token.
    jwt_secret: SecretStr = Field(min_length=MIN_JWT_SECRET_LENGTH)
    jwt_ttl_seconds: int = Field(default=DEFAULT_JWT_TTL_SECONDS, ge=MIN_JWT_TTL_SECONDS)

    # Sandbox eksekusi kode (FR-49): URL service `sandbox-runner` dan token bersamanya. Kosong
    # berarti tool `run_python`/`run_shell` tidak di bind ke agent.
    sandbox_url: str | None = None
    sandbox_token: SecretStr | None = None
    sandbox_timeout_seconds: int = Field(
        default=DEFAULT_SANDBOX_TIMEOUT_SECONDS,
        ge=MIN_SANDBOX_TIMEOUT_SECONDS,
        le=MAX_SANDBOX_TIMEOUT_SECONDS,
    )

    # Data source read-only (FR-51). File registry yang tidak ada berarti tanpa data source.
    data_sources_file: Path = DEFAULT_DATA_SOURCES_FILE
    sql_max_rows: int = Field(
        default=DEFAULT_SQL_MAX_ROWS, ge=MIN_SQL_MAX_ROWS, le=MAX_SQL_MAX_ROWS
    )
    sql_timeout_seconds: int = Field(
        default=DEFAULT_SQL_TIMEOUT_SECONDS, ge=MIN_SQL_TIMEOUT_SECONDS, le=MAX_SQL_TIMEOUT_SECONDS
    )
    profile_exact_max_rows: int = Field(
        default=DEFAULT_PROFILE_EXACT_MAX_ROWS, ge=MIN_PROFILE_EXACT_MAX_ROWS
    )

    # File artifact (FR-46). Metadata di Postgres, isi file di direktori ini (volume di compose).
    artifact_dir: Path = DEFAULT_ARTIFACT_DIR
    artifact_max_bytes: int = Field(default=DEFAULT_ARTIFACT_MAX_BYTES, ge=MIN_ARTIFACT_MAX_BYTES)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_cors_origins(cls, value: object) -> object:
        """Pisahkan `"a, b"` menjadi `["a", "b"]` (lihat `split_comma_list`)."""
        return split_comma_list(value)

    @model_validator(mode="after")
    def _require_sandbox_token(self) -> Self:
        """`SANDBOX_URL` tanpa `SANDBOX_TOKEN` ditolak, supaya runner tidak dipanggil tanpa token.

        Raises:
            ValueError: Jika `SANDBOX_URL` terisi tetapi `SANDBOX_TOKEN` kosong.
        """
        if self.sandbox_url is not None and self.sandbox_token is None:
            raise ValueError("SANDBOX_TOKEN is required when SANDBOX_URL is set")
        return self


if __name__ == "__main__":
    print(ServerSettings(_env_file=None, use_fake_model=True, jwt_secret="x" * 32))
