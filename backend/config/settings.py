"""Application settings using Pydantic Settings and Secret Manager integration."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from backend.config.secrets import get_secret_manager_client


class AppSettings(BaseSettings):
    """Typed runtime configuration for LexiSprint backend and ADK agents."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = Field(default="local", description="Runtime environment (local|production)")
    log_level: str = Field(default="INFO", description="Structured log level")

    # Google GenAI / Vertex AI
    google_api_key: str | None = Field(default=None, description="Gemini API key (never hardcoded)")
    google_genai_use_vertexai: bool = Field(default=False)
    google_cloud_project: str = Field(default="")
    google_cloud_location: str = Field(default="global")

    # Strategic Model Routing
    fast_model_name: str = Field(
        default="gemini-3.8-flash",
        description="Low-latency model for routing, source ingestion, and session planning.",
    )
    reasoning_model_name: str = Field(
        default="gemini-4-neon",
        description="High-reasoning model for domain quiz synthesis and subjective grading.",
    )

    # Persistent Storage
    database_url: str = Field(default="sqlite+aiosqlite:///./data/lexisprint.db")
    adk_session_db_url: str = Field(default="sqlite:///./data/adk_sessions.db")

    # Observability
    otel_service_name: str = Field(default="lexisprint-agent")
    otel_exporter_type: str = Field(default="console")  # console | otlp | cloud_trace
    otel_exporter_otlp_endpoint: str = Field(default="")

    # Security & Guardrails
    enable_cloud_secret_manager: bool = Field(default=False)
    enable_cloud_dlp: bool = Field(default=False)
    enable_model_armor: bool = Field(default=False)
    model_armor_template_id: str = Field(default="")

    # Quiz & Learning Defaults
    default_user_id: str = Field(default="default-learner")
    default_vocab_count: int = Field(default=7, ge=0, le=30)
    default_reading_count: int = Field(default=3, ge=0, le=20)
    default_reading_wpm: int = Field(default=180, ge=80, le=400)
    pass_score_threshold: int = Field(default=70, ge=0, le=100)
    bulk_import_hitl_threshold: int = Field(default=20, ge=1, le=200)

    def resolve_google_api_key(self) -> str | None:
        """Resolve GOOGLE_API_KEY via Secret Manager when enabled, else env."""
        if self.enable_cloud_secret_manager:
            secret = get_secret_manager_client().get_secret(
                secret_id="google-api-key",
                env_fallback="GOOGLE_API_KEY",
            )
            if secret:
                return secret
        return self.google_api_key

    def ensure_data_dir(self) -> None:
        """Ensure local SQLite data directory exists."""
        if self.database_url.startswith("sqlite"):
            Path("data").mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    """Return cached AppSettings instance."""
    settings = AppSettings()
    settings.ensure_data_dir()
    return settings
