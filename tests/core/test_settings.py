import importlib
from pathlib import Path

import pytest
from pydantic import ValidationError

from agent_service.core.constants import (
    DEFAULT_AGENT_RECURSION_LIMIT,
    DEFAULT_CONTEXT_MAX_TOKENS,
    DEFAULT_DATABASE_URL,
    DEFAULT_JWT_TTL_SECONDS,
    DEFAULT_LLM_MAX_TOKENS,
    DEFAULT_PORT,
    DEFAULT_TOOL_MAX_CONSECUTIVE_ERRORS,
    FAKE_MODEL_NAME,
    MIN_AGENT_RECURSION_LIMIT,
    MIN_CONTEXT_MAX_TOKENS,
)
from agent_service.core.settings import Settings

REAL_LLM_ENV = {
    "LLM_BASE_URL": "https://llm.example/v1",
    "LLM_API_KEY": "sk-test",
    "DEFAULT_MODEL": "gpt-test",
}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, test_jwt_secret: str) -> None:
    """Hapus semua env var milik Settings agar test tidak dipengaruhi mesin developer.

    `JWT_SECRET` diisi ulang dengan nilai test karena wajib. Test validasinya menghapusnya sendiri.
    """
    for field_name in Settings.model_fields:
        monkeypatch.delenv(field_name.upper(), raising=False)
    monkeypatch.setenv("JWT_SECRET", test_jwt_secret)


def set_env(monkeypatch: pytest.MonkeyPatch, values: dict[str, str]) -> None:
    for name, value in values.items():
        monkeypatch.setenv(name, value)


def test_module_import_creates_no_settings_instance() -> None:
    module = importlib.import_module("agent_service.core.settings")

    instances = [value for value in vars(module).values() if isinstance(value, Settings)]

    assert instances == []


def test_fake_mode_needs_no_llm_config() -> None:
    settings = Settings(_env_file=None, use_fake_model=True)

    assert settings.default_model == FAKE_MODEL_NAME
    assert settings.available_models == [FAKE_MODEL_NAME]


def test_missing_llm_config_lists_every_missing_env_var() -> None:
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)

    message = str(error.value)
    for env_name in REAL_LLM_ENV:
        assert env_name in message


def test_reads_llm_config_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, REAL_LLM_ENV)

    settings = Settings(_env_file=None)

    assert settings.llm_base_url == "https://llm.example/v1"
    assert settings.default_model == "gpt-test"
    assert settings.available_models == ["gpt-test"]
    assert settings.port == DEFAULT_PORT


def test_api_key_is_hidden_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, REAL_LLM_ENV)

    settings = Settings(_env_file=None)

    assert "sk-test" not in repr(settings)
    assert settings.llm_api_key is not None
    assert settings.llm_api_key.get_secret_value() == "sk-test"


def test_available_models_is_split_on_commas(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, REAL_LLM_ENV | {"AVAILABLE_MODELS": " gpt-test, gpt-big ,,"})

    settings = Settings(_env_file=None)

    assert settings.available_models == ["gpt-test", "gpt-big"]


def test_default_model_outside_allowlist_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, REAL_LLM_ENV | {"AVAILABLE_MODELS": "gpt-big"})

    with pytest.raises(ValidationError, match="not in AVAILABLE_MODELS"):
        Settings(_env_file=None)


def test_fake_mode_keeps_real_default_and_adds_fake(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, REAL_LLM_ENV | {"USE_FAKE_MODEL": "true"})

    settings = Settings(_env_file=None)

    assert settings.default_model == "gpt-test"
    assert settings.available_models == ["gpt-test", FAKE_MODEL_NAME]


def test_empty_env_value_counts_as_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, {"USE_FAKE_MODEL": "true", "DEFAULT_MODEL": ""})

    settings = Settings(_env_file=None)

    assert settings.default_model == FAKE_MODEL_NAME


@pytest.mark.parametrize("port", ["0", "65536"])
def test_port_outside_valid_range_is_rejected(monkeypatch: pytest.MonkeyPatch, port: str) -> None:
    set_env(monkeypatch, {"USE_FAKE_MODEL": "true", "PORT": port})

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_invalid_log_level_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, {"USE_FAKE_MODEL": "true", "LOG_LEVEL": "LOUD"})

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_reads_values_from_env_file(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("USE_FAKE_MODEL=true\nPORT=9000\n", encoding="utf-8")

    settings = Settings(_env_file=env_file)

    assert settings.use_fake_model is True
    assert settings.port == 9000


def test_firecrawl_api_key_is_optional_and_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings(_env_file=None, use_fake_model=True).firecrawl_api_key is None

    monkeypatch.setenv("FIRECRAWL_API_KEY", "fc-test")
    settings = Settings(_env_file=None, use_fake_model=True)

    assert settings.firecrawl_api_key is not None
    assert settings.firecrawl_api_key.get_secret_value() == "fc-test"
    assert "fc-test" not in repr(settings)


def test_llm_max_tokens_has_default_and_reads_env(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings(_env_file=None, use_fake_model=True).llm_max_tokens == DEFAULT_LLM_MAX_TOKENS

    monkeypatch.setenv("LLM_MAX_TOKENS", "512")

    assert Settings(_env_file=None, use_fake_model=True).llm_max_tokens == 512


@pytest.mark.parametrize("max_tokens", ["0", "-1", "many"])
def test_invalid_llm_max_tokens_is_rejected(
    monkeypatch: pytest.MonkeyPatch, max_tokens: str
) -> None:
    set_env(monkeypatch, {"USE_FAKE_MODEL": "true", "LLM_MAX_TOKENS": max_tokens})

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_context_max_tokens_has_default_and_reads_env(monkeypatch: pytest.MonkeyPatch) -> None:
    default = Settings(_env_file=None, use_fake_model=True).context_max_tokens

    monkeypatch.setenv("CONTEXT_MAX_TOKENS", "32000")

    assert default == DEFAULT_CONTEXT_MAX_TOKENS == 16000
    assert Settings(_env_file=None, use_fake_model=True).context_max_tokens == 32000


@pytest.mark.parametrize("max_tokens", [str(MIN_CONTEXT_MAX_TOKENS - 1), "many"])
def test_too_small_context_budget_is_rejected(
    monkeypatch: pytest.MonkeyPatch, max_tokens: str
) -> None:
    set_env(monkeypatch, {"USE_FAKE_MODEL": "true", "CONTEXT_MAX_TOKENS": max_tokens})

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_llm_max_tokens_param_defaults_to_max_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    assert Settings(_env_file=None, use_fake_model=True).llm_max_tokens_param == "max_tokens"

    monkeypatch.setenv("LLM_MAX_TOKENS_PARAM", "max_completion_tokens")

    settings = Settings(_env_file=None, use_fake_model=True)
    assert settings.llm_max_tokens_param == "max_completion_tokens"


def test_unknown_llm_max_tokens_param_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, {"USE_FAKE_MODEL": "true", "LLM_MAX_TOKENS_PARAM": "num_predict"})

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_database_url_defaults_to_compose_postgres() -> None:
    settings = Settings(_env_file=None, use_fake_model=True)

    assert settings.database_url.get_secret_value() == DEFAULT_DATABASE_URL


def test_database_url_is_read_from_env_and_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    url = "postgres://app:hunter2@db.internal:5432/agents"
    set_env(monkeypatch, {"USE_FAKE_MODEL": "true", "DATABASE_URL": url})

    settings = Settings(_env_file=None)

    assert settings.database_url.get_secret_value() == url
    assert "hunter2" not in repr(settings)


@pytest.mark.parametrize("url", ["sqlite:///checkpoints.db", "mysql://u:p@h/db", "checkpoints.db"])
def test_non_postgres_database_url_is_rejected(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    set_env(monkeypatch, {"USE_FAKE_MODEL": "true", "DATABASE_URL": url})

    with pytest.raises(ValidationError, match="postgresql://"):
        Settings(_env_file=None)


def test_jwt_secret_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JWT_SECRET")

    with pytest.raises(ValidationError, match="jwt_secret"):
        Settings(_env_file=None, use_fake_model=True)


def test_short_jwt_secret_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET", "too-short")

    with pytest.raises(ValidationError, match="jwt_secret"):
        Settings(_env_file=None, use_fake_model=True)


def test_jwt_secret_is_hidden_and_ttl_defaults_to_twelve_hours(test_jwt_secret: str) -> None:
    settings = Settings(_env_file=None, use_fake_model=True)

    assert settings.jwt_ttl_seconds == DEFAULT_JWT_TTL_SECONDS == 12 * 3600
    assert test_jwt_secret not in repr(settings)


def test_too_short_jwt_ttl_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    set_env(monkeypatch, {"USE_FAKE_MODEL": "true", "JWT_TTL_SECONDS": "5"})

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_cors_origins_are_split_on_commas(monkeypatch: pytest.MonkeyPatch) -> None:
    origins = "http://localhost:5173, https://demo.example ,"
    set_env(monkeypatch, {"USE_FAKE_MODEL": "true", "CORS_ORIGINS": origins})

    settings = Settings(_env_file=None)

    assert settings.cors_origins == ["http://localhost:5173", "https://demo.example"]


def test_cors_origins_default_to_none_allowed() -> None:
    assert Settings(_env_file=None, use_fake_model=True).cors_origins == []


def test_step_and_retry_limits_have_defaults_and_read_env(monkeypatch: pytest.MonkeyPatch) -> None:
    default = Settings(_env_file=None, use_fake_model=True)

    set_env(monkeypatch, {"AGENT_RECURSION_LIMIT": "80", "TOOL_MAX_CONSECUTIVE_ERRORS": "5"})
    configured = Settings(_env_file=None, use_fake_model=True)

    assert (default.agent_recursion_limit, default.tool_max_consecutive_errors) == (50, 3)
    assert DEFAULT_AGENT_RECURSION_LIMIT == 50
    assert DEFAULT_TOOL_MAX_CONSECUTIVE_ERRORS == 3
    assert (configured.agent_recursion_limit, configured.tool_max_consecutive_errors) == (80, 5)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("AGENT_RECURSION_LIMIT", str(MIN_AGENT_RECURSION_LIMIT - 1)),
        ("TOOL_MAX_CONSECUTIVE_ERRORS", "0"),
    ],
)
def test_too_small_step_or_retry_limit_is_rejected(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    set_env(monkeypatch, {"USE_FAKE_MODEL": "true", name: value})

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_data_source_settings_have_defaults_and_read_env(monkeypatch: pytest.MonkeyPatch) -> None:
    default = Settings(_env_file=None, use_fake_model=True)

    set_env(
        monkeypatch,
        {
            "DATA_SOURCES_FILE": "config/sources.yaml",
            "SQL_MAX_ROWS": "500",
            "SQL_TIMEOUT_SECONDS": "5",
            "PROFILE_EXACT_MAX_ROWS": "1000",
        },
    )
    configured = Settings(_env_file=None, use_fake_model=True)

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
        Settings(_env_file=None)
