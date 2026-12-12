"""Configuration for the OTRA AI runtime.

This module is deliberately separate from :mod:`otra.config`:

* the ingestion CLI must keep working with no AI configuration at all;
* the AI service must start with no provider credentials and report honest
  "unavailable" states instead of failing;
* credentials never live in source, logs or responses.

Every value is read from the environment (optionally ``backend/.env``). Keys use
:class:`pydantic.SecretStr` so an accidental ``repr()``/log line cannot print
them.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]

# Exact identifiers supplied by the owner. These are defaults only; each can be
# overridden from the environment without touching source.
DEFAULT_NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
DEFAULT_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

DEFAULT_NVIDIA_MODELS = {
    "mistral_large": "mistralai/mistral-large-4-1t-a52b",
    "nemotron_bolt": "nvidia/nemotron-3.5-bolt-e4b",
    "step_preview": "stepfun-ai/step-5-preview",
    "muse_glimmer": "meta/muse-glimmer-30b",
    "gpt_oss": "openai/gpt-oss-20b",
}

DEFAULT_EXPLAIN_CHAIN = "nemotron_bolt,gpt_oss,mistral_large,step_preview,muse_glimmer,openrouter"
DEFAULT_CHAT_CHAIN = "gpt_oss,mistral_large,nemotron_bolt,step_preview,muse_glimmer,openrouter"
DEFAULT_PROFESSIONAL_CHAIN = (
    "mistral_large,step_preview,gpt_oss,nemotron_bolt,muse_glimmer,openrouter"
)


class AISettings(BaseSettings):
    """Runtime settings for the AI service."""

    model_config = SettingsConfigDict(
        env_file=BACKEND_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- service -------------------------------------------------------
    ai_enabled: bool = Field(default=True, description="Feature flag for all AI endpoints.")
    ai_kill_switch: bool = Field(
        default=False,
        description="When true every AI endpoint refuses requests immediately.",
    )
    ai_cors_origins: str = Field(
        default="http://localhost:4173,http://127.0.0.1:4173",
        description="Comma-separated exact origins. Never '*'.",
    )
    ai_host: str = "127.0.0.1"
    ai_port: int = Field(default=8787, ge=1, le=65535)

    # --- budgets and timeouts -----------------------------------------
    ai_total_budget_seconds: float = Field(default=45.0, ge=5.0, le=180.0)
    ai_request_timeout_seconds: float = Field(default=25.0, ge=2.0, le=120.0)
    ai_max_output_tokens: int = Field(default=900, ge=64, le=4096)
    ai_chat_max_output_tokens: int = Field(default=700, ge=64, le=4096)
    ai_max_input_chars: int = Field(default=4000, ge=200, le=20000)
    ai_max_concurrent: int = Field(default=8, ge=1, le=64)
    ai_cache_ttl_seconds: int = Field(default=3600, ge=0, le=86400)
    ai_cache_max_entries: int = Field(default=256, ge=8, le=4096)
    ai_strict_numbers: bool = Field(
        default=True,
        description="Reject explanations containing numbers absent from validated context.",
    )
    ai_prompt_version: str = "2026-11-16.1"

    # --- research ------------------------------------------------------
    ai_research_enabled: bool = Field(
        default=True,
        description="Allow the chat Brain to retrieve external evidence when needed.",
    )
    ai_research_max_sources: int = Field(default=8, ge=1, le=20)
    ai_research_max_queries: int = Field(default=3, ge=1, le=6)
    ai_research_timeout_seconds: float = Field(default=18.0, ge=3.0, le=60.0)
    ai_research_discovery_seconds: float = Field(
        default=9.0,
        ge=1.0,
        le=30.0,
        description=(
            "How long the answer waits for discovery. A slower provider keeps running "
            "in the background instead of blocking the response."
        ),
    )
    ai_research_cache_ttl_seconds: int = Field(default=900, ge=0, le=86400)
    ai_research_max_output_tokens: int = Field(default=2200, ge=256, le=4096)
    ai_research_chat_max_words: int = Field(default=1000, ge=100, le=2000)
    ai_research_concurrency: int = Field(
        default=6, ge=1, le=16, description="Parallel provider requests per research bundle."
    )
    ai_research_page_concurrency: int = Field(
        default=3, ge=1, le=8, description="Parallel source-page fetches."
    )
    ai_research_page_fetches: int = Field(
        default=3, ge=1, le=8, description="How many discovered pages are read in full."
    )
    ai_research_allow_reference: bool = Field(
        default=False,
        description="Allow reference-tier sources (e.g. encyclopaedias) as a last resort.",
    )

    # --- abuse controls -----------------------------------------------
    ai_rate_window_seconds: int = Field(default=3600, ge=60, le=86400)
    ai_session_limit: int = Field(default=60, ge=1, le=10000)
    ai_ip_limit: int = Field(default=120, ge=1, le=100000)
    ai_daily_limit: int = Field(default=2000, ge=1, le=1000000)
    ai_daily_token_limit: int = Field(default=300_000, ge=1000, le=100_000_000)
    ai_max_request_bytes: int = Field(default=32_000, ge=512, le=1_000_000)

    # --- NVIDIA NIM ----------------------------------------------------
    nvidia_base_url: str = DEFAULT_NVIDIA_BASE_URL
    # One NVIDIA key can call every catalog model. A slot-specific key wins;
    # this shared key fills any slot left empty so activation needs one
    # credential rather than five copies of the same one.
    nvidia_api_key: SecretStr = SecretStr("")
    nvidia_api_key_mistral_large: SecretStr = SecretStr("")
    nvidia_api_key_nemotron_bolt: SecretStr = SecretStr("")
    nvidia_api_key_step_preview: SecretStr = SecretStr("")
    nvidia_api_key_muse_oss: SecretStr = SecretStr("")
    nvidia_api_key_gpt_oss: SecretStr = SecretStr("")

    nvidia_model_mistral_large: str = DEFAULT_NVIDIA_MODELS["mistral_large"]
    nvidia_model_nemotron_bolt: str = DEFAULT_NVIDIA_MODELS["nemotron_bolt"]
    nvidia_model_step_preview: str = DEFAULT_NVIDIA_MODELS["step_preview"]
    nvidia_model_muse_glimmer: str = DEFAULT_NVIDIA_MODELS["muse_glimmer"]
    nvidia_model_gpt_oss: str = DEFAULT_NVIDIA_MODELS["gpt_oss"]

    # --- OpenRouter ----------------------------------------------------
    openrouter_base_url: str = DEFAULT_OPENROUTER_BASE_URL
    openrouter_api_key: SecretStr = SecretStr("")
    openrouter_model: str = ""

    # --- routing -------------------------------------------------------
    ai_explain_chain: str = DEFAULT_EXPLAIN_CHAIN
    ai_chat_chain: str = DEFAULT_CHAT_CHAIN
    ai_professional_chain: str = DEFAULT_PROFESSIONAL_CHAIN

    # --- text to speech ------------------------------------------------
    tts_enabled: bool = False
    tts_provider: str = ""
    tts_api_key: SecretStr = SecretStr("")
    tts_base_url: str = ""
    tts_model: str = ""
    tts_voice_id: str = ""
    tts_language: str = "en"
    tts_audio_format: str = "mp3"
    tts_timeout_seconds: float = Field(default=25.0, ge=2.0, le=120.0)
    tts_max_chars: int = Field(default=2000, ge=100, le=20000)
    tts_max_bytes: int = Field(default=5_000_000, ge=10_000, le=50_000_000)

    @field_validator("ai_cors_origins")
    @classmethod
    def _no_wildcard(cls, value: str) -> str:
        if "*" in value:
            raise ValueError("ai_cors_origins must list exact origins; '*' is not allowed")
        return value

    @field_validator("ai_strict_numbers")
    @classmethod
    def _keep_strict(cls, value: bool) -> bool:
        return value

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.ai_cors_origins.split(",") if o.strip()]

    @property
    def explain_chain(self) -> list[str]:
        return [c.strip() for c in self.ai_explain_chain.split(",") if c.strip()]

    @property
    def chat_chain(self) -> list[str]:
        return [c.strip() for c in self.ai_chat_chain.split(",") if c.strip()]

    @property
    def professional_chain(self) -> list[str]:
        return [c.strip() for c in self.ai_professional_chain.split(",") if c.strip()]

    @property
    def tts_configured(self) -> bool:
        return bool(
            self.tts_enabled
            and self.tts_base_url
            and self.tts_model
            and self.tts_voice_id
        )

    def provider_keys(self) -> dict[str, str]:
        """Resolved NVIDIA keys, keyed by slot. Never log the returned values.

        A slot without its own key falls back to ``NVIDIA_API_KEY``.
        """
        shared = self.nvidia_api_key.get_secret_value()
        return {
            "mistral_large": self.nvidia_api_key_mistral_large.get_secret_value() or shared,
            "nemotron_bolt": self.nvidia_api_key_nemotron_bolt.get_secret_value() or shared,
            "step_preview": self.nvidia_api_key_step_preview.get_secret_value() or shared,
            "muse_glimmer": self.nvidia_api_key_muse_oss.get_secret_value() or shared,
            "gpt_oss": self.nvidia_api_key_gpt_oss.get_secret_value() or shared,
        }

    def configured_provider_slots(self) -> dict[str, bool]:
        """Names only, safe to return from an endpoint or write to a log."""
        return {slot: bool(key) for slot, key in self.provider_keys().items()} | {
            "openrouter": bool(
                self.openrouter_api_key.get_secret_value() and self.openrouter_model
            )
        }
