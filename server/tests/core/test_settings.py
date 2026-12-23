from pathlib import Path

import pytest
from agent_api.core.settings import ServerSettings
from pydantic import ValidationError

from agent_service.core.constants import DEFAULT_JWT_TTL_SECONDS, DEFAULT_PORT


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, test_jwt_secret: str) -> None:
    """Hapus semua env var milik ServerSettings agar test tidak dipengaruhi mesin developer.

    `JWT_SECRET` diisi ulang dengan nilai test karena wajib. Test validasinya menghapusnya sendiri.
    """
    for field_name in ServerSettings.model_fields:
        monkeypatch.delenv(field_name.upper(), raising=False)
    monkeypatch.setenv("JWT_SECRET", test_jwt_secret)


def set_env(monkeypatch: pytest.MonkeyPatch, values: dict[str, str]) -> None:
    for name, value in values.items():
        monkeypatch.setenv(name, value)


def test_server_settings_extend_library_settings(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("USE_FAKE_MODEL=true\nPORT=9000\nLOG_LEVEL=DEBUG\n", encoding="utf-8")

    settings = ServerSettings(_env_file=env_file)

    assert settings.port == 9000
    assert settings.log_level == "DEBUG"
    assert ServerSettings(_env_file=None, use_fake_model=True).port == DEFAULT_PORT


@pytest.mark.parametrize("port", ["0", "65536"])
def test_port_outside_valid_range_is_rejected(monkeypatch: pytest.MonkeyPatch, port: str) -> None:
    set_env(monkeypatch, {"USE_FAKE_MODEL": "true", "PORT": port})

    with pytest.raises(ValidationError):
        ServerSettings(_env_file=None)


def test_jwt_secret_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JWT_SECRET")

    with pytest.raises(ValidationError, match="jwt_secret"):
        ServerSettings(_env_file=None, use_fake_model=True)


def test_short_jwt_secret_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET", "too-short")

    with pytest.raises(ValidationError, match="jwt_secret"):
        ServerSettings(_env_file=None, use_fake_model=True)


def test_jwt_secret_is_hidden_and_ttl_defaults_to_twelve_hours(test_jwt_secret: str) -> None:
    settings = ServerSettings(_env_file=None, use_fake_model=True)

    assert settings.jwt_ttl_seconds == DEFAULT_JWT_TTL_SECONDS == 12 * 3600
    assert test_jwt_secret not in repr(settings)


def test_too_short_jwt_ttl_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, {"USE_FAKE_MODEL": "true", "JWT_TTL_SECONDS": "5"})

    with pytest.raises(ValidationError):
        ServerSettings(_env_file=None)


def test_cors_origins_are_split_on_commas(monkeypatch: pytest.MonkeyPatch) -> None:
    origins = "http://localhost:5173, https://demo.example ,"
    set_env(monkeypatch, {"USE_FAKE_MODEL": "true", "CORS_ORIGINS": origins})

    settings = ServerSettings(_env_file=None)

    assert settings.cors_origins == ["http://localhost:5173", "https://demo.example"]


def test_cors_origins_default_to_none_allowed() -> None:
    assert ServerSettings(_env_file=None, use_fake_model=True).cors_origins == []


def test_sandbox_url_requires_a_token() -> None:
    with pytest.raises(ValidationError, match="SANDBOX_TOKEN"):
        ServerSettings(_env_file=None, use_fake_model=True, sandbox_url="http://runner:8080")


def test_sandbox_url_with_token_is_accepted() -> None:
    settings = ServerSettings(
        _env_file=None,
        use_fake_model=True,
        sandbox_url="http://runner:8080",
        sandbox_token="runner-token",
    )

    assert settings.sandbox_url == "http://runner:8080"
    assert "runner-token" not in repr(settings)


def test_data_source_settings_have_defaults_and_read_env(monkeypatch: pytest.MonkeyPatch) -> None:
    default = ServerSettings(_env_file=None, use_fake_model=True)

    set_env(
        monkeypatch,
        {
            "DATA_SOURCES_FILE": "config/sources.yaml",
            "SQL_MAX_ROWS": "500",
            "SQL_TIMEOUT_SECONDS": "5",
            "PROFILE_EXACT_MAX_ROWS": "1000",
        },
    )
    configured = ServerSettings(_env_file=None, use_fake_model=True)

    assert default.data_sources_file == Path("server/config/datasources.yaml")
    assert (default.sql_max_rows, default.sql_timeout_seconds) == (10_000, 30)
    assert default.profile_exact_max_rows == 1_000_000
    assert configured.data_sources_file == Path("config/sources.yaml")
    assert (configured.sql_max_rows, configured.sql_timeout_seconds) == (500, 5)
    assert configured.profile_exact_max_rows == 1000


@pytest.mark.parametrize(
    ("name", "value"),
    [("SQL_MAX_ROWS", "0"), ("SQL_TIMEOUT_SECONDS", "0"), ("SQL_TIMEOUT_SECONDS", "601")],
)
def test_out_of_range_sql_limits_are_rejected(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    set_env(monkeypatch, {"USE_FAKE_MODEL": "true", name: value})

    with pytest.raises(ValidationError):
        ServerSettings(_env_file=None)
