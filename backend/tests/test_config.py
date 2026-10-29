"""Configuration loading, validation and secret-handling behaviour."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from otra.config import Settings, reset_settings

CREDENTIAL_VARS = (
    "FRED_API_KEY",
    "BEA_API_KEY",
    "BLS_API_KEY",
    "COINGECKO_API_KEY",
    "NEWSAPI_KEY",
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "OTRA_ADMIN_TOKEN",
)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch):
    """Isolate tests from the developer's shell environment."""
    for var in CREDENTIAL_VARS + ("OTRA_ENV", "CORS_ORIGINS", "HTTP_TIMEOUT_SECONDS", "HTTP_RETRIES"):
        monkeypatch.delenv(var, raising=False)
    for var in CREDENTIAL_VARS:
        monkeypatch.setenv(var, "")
    reset_settings()
    yield
    for var in CREDENTIAL_VARS:
        monkeypatch.delenv(var, raising=False)
    reset_settings()


def _settings(**overrides: str) -> Settings:
    return Settings(**overrides)  # type: ignore[arg-type]


def test_starts_without_any_credential() -> None:
    s = _settings(OTRA_ENV="development")
    assert s.configured_sources() == {
        "fred": False,
        "bea": False,
        "bls": False,
        "coingecko": False,
        "newsapi": False,
        "llm": False,
    }
    assert s.masked_sources() == frozenset()


def test_credentials_detected_without_exposing_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FRED_API_KEY", "super-secret-fred-value-0123456789")
    reset_settings()
    s = Settings()
    assert s.masked_sources() == frozenset({"fred"})
    assert s.configured_sources()["fred"] is True
    # The public reporting surface must never carry the value.
    assert "super-secret" not in str(s.configured_sources())
    assert "super-secret" not in repr(s.masked_sources())


def test_rejects_unknown_environment() -> None:
    with pytest.raises(ValidationError):
        _settings(OTRA_ENV="production-ish")


def test_cors_rejects_wildcard() -> None:
    with pytest.raises(ValueError):
        _settings(CORS_ORIGINS="*").cors_origin_list


def test_cors_rejects_wildcard_mixed_with_real_origins() -> None:
    with pytest.raises(ValueError):
        _settings(CORS_ORIGINS="https://a.example,*").cors_origin_list


def test_cors_parses_explicit_allowlist() -> None:
    s = _settings(CORS_ORIGINS="https://a.example, https://b.example ,")
    assert s.cors_origin_list == ["https://a.example", "https://b.example"]


def test_admin_is_disabled_when_token_absent() -> None:
    assert not _settings().admin_enabled


def test_admin_enabled_with_token() -> None:
    assert _settings(OTRA_ADMIN_TOKEN="a-long-random-token-value").admin_enabled


def test_numeric_bounds_are_enforced() -> None:
    with pytest.raises(ValidationError):
        _settings(HTTP_TIMEOUT_SECONDS="0")
    with pytest.raises(ValidationError):
        _settings(HTTP_TIMEOUT_SECONDS="9999")
    with pytest.raises(ValidationError):
        _settings(HTTP_RETRIES="50")


def test_insecure_urls_default_off() -> None:
    assert _settings().allow_insecure_urls is False


def test_is_production_flag() -> None:
    assert not _settings(OTRA_ENV="development").is_production
    assert _settings(OTRA_ENV="production").is_production


def test_settings_create_directories(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setenv("OTRA_DATA_DIR", str(tmp_path / "d"))
    monkeypatch.setenv("OTRA_SNAPSHOT_DIR", str(tmp_path / "s"))
    monkeypatch.setenv("OTRA_RAW_DIR", str(tmp_path / "d" / "raw"))
    monkeypatch.setenv("OTRA_LOG_DIR", str(tmp_path / "logs"))
    reset_settings()
    from otra.config import get_settings

    s = get_settings()
    assert (tmp_path / "d").is_dir()
    assert (tmp_path / "s").is_dir()
    assert s.otra_data_dir == tmp_path / "d"
    assert s.otra_snapshot_dir == tmp_path / "s"
