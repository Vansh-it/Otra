"""Application configuration.

Every secret is read from the environment (optionally via a local ``.env`` file).
No default value in this module is a usable credential. The application must start
and run without any provider key: keys only gate the specific source that needs
them.
"""

from __future__ import annotations

from pathlib import Path
from typing import FrozenSet

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent


class Settings(BaseSettings):
    """Runtime settings, sourced from environment variables and ``.env``."""

    model_config = SettingsConfigDict(
        env_file=BACKEND_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- environment -------------------------------------------------
    otra_env: str = Field(default="development", description="development | production")
    otra_version: str = Field(default="0.1.0")

    # --- filesystem layout -------------------------------------------
    otra_data_dir: Path = BACKEND_ROOT / "data"
    otra_snapshot_dir: Path = BACKEND_ROOT / "snapshots"
    otra_raw_dir: Path = BACKEND_ROOT / "data" / "raw"
    otra_log_dir: Path = BACKEND_ROOT / "logs"

    # --- HTTP client --------------------------------------------------
    http_timeout_seconds: float = Field(default=20.0, ge=1.0, le=120.0)
    http_retries: int = Field(default=3, ge=0, le=6)
    http_backoff_seconds: float = Field(default=1.0, ge=0.0, le=30.0)
    http_max_bytes: int = Field(default=50_000_000, ge=1024, description="Hard cap on response size.")
    http_user_agent: str = "OTRA-Research/1.0 (+https://github.com/; contact via repository)"

    # --- outbound safety ---------------------------------------------
    allow_insecure_urls: bool = Field(
        default=False,
        description="Must stay false. Only tests may flip this to reach local fixtures.",
    )

    # --- provider credentials (all optional) --------------------------
    fred_api_key: str = ""
    bea_api_key: str = ""
    bls_api_key: str = ""
    coingecko_api_key: str = ""
    newsapi_key: str = ""
    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_model: str = ""

    # --- service security --------------------------------------------
    otra_admin_token: str = Field(
        default="",
        description="Bearer token required for admin/refresh endpoints. Empty disables them.",
    )

    # --- rate limiting (requests per minute) --------------------------
    rate_limit_read_rpm: int = Field(default=60, ge=1, le=10_000)
    rate_limit_admin_rpm: int = Field(default=10, ge=1, le=1_000)

    # --- CORS allowlist ------------------------------------------------
    cors_origins: str = Field(default="http://localhost:4173,http://127.0.0.1:4173")

    # --- pipeline -------------------------------------------------------
    pipeline_lock_timeout_seconds: int = Field(default=5, ge=1, le=300)

    # --- validators -----------------------------------------------------
    @field_validator("otra_env")
    @classmethod
    def _known_env(cls, value: str) -> str:
        allowed = {"development", "test", "staging", "production"}
        if value not in allowed:
            raise ValueError(f"otra_env must be one of {sorted(allowed)}")
        return value

    @property
    def is_production(self) -> bool:
        return self.otra_env == "production"

    @property
    def cors_origin_list(self) -> list[str]:
        """Explicit allowlist. ``*`` is never produced."""
        origins = [o.strip() for o in self.cors_origins.split(",") if o.strip()]
        if any(o == "*" for o in origins):
            raise ValueError("cors_origins must not contain '*'; list explicit origins")
        return origins

    @property
    def admin_enabled(self) -> bool:
        return bool(self.otra_admin_token)

    def configured_sources(self) -> dict[str, bool]:
        """Which optional provider credentials are present (names only, never values)."""
        return {
            "fred": bool(self.fred_api_key),
            "bea": bool(self.bea_api_key),
            "bls": bool(self.bls_api_key),
            "coingecko": bool(self.coingecko_api_key),
            "newsapi": bool(self.newsapi_key),
            "llm": bool(self.llm_api_key and self.llm_base_url),
        }

    def masked_sources(self) -> FrozenSet[str]:
        return frozenset(k for k, v in self.configured_sources().items() if v)


_settings: Settings | None = None


def get_settings() -> Settings:
    """Return the process-wide settings object (created on first use)."""
    global _settings
    if _settings is None:
        _settings = Settings()
        for attr in ("otra_data_dir", "otra_snapshot_dir", "otra_raw_dir", "otra_log_dir"):
            Path(getattr(_settings, attr)).mkdir(parents=True, exist_ok=True)
    return _settings


def reset_settings() -> None:
    """Drop cached settings. Used by tests that mutate the environment."""
    global _settings
    _settings = None
