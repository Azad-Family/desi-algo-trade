"""Centralized configuration — all environment variables in one place.

Usage:
    from config import settings
    settings.mongo_url
    settings.google_gemini_key
"""
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # ── Database ──────────────────────────────────────────────────────────────
    db_backend: str = "mongodb"
    mongo_url: str = ""
    db_name: str = "trading_db"
    postgres_url: str = ""

    # ── Upstox ───────────────────────────────────────────────────────────────
    upstox_use_sandbox: bool = True
    upstox_access_token: str = ""
    upstox_sandbox_access_token: str = ""
    # OAuth2 flow
    upstox_client_id: str = ""
    upstox_client_secret: str = ""
    # Must match exactly what's registered in the Upstox Developer Portal
    upstox_redirect_uri: str = "http://127.0.0.1:8222/redirect"

    # ── Gemini ───────────────────────────────────────────────────────────────
    google_gemini_key: str = ""
    # Comma-separated model priority list, e.g. "gemini-2.0-flash,gemini-1.5-pro"
    gemini_model_priority: str = ""

    # ── Server ───────────────────────────────────────────────────────────────
    cors_origins: str = "*"
    log_level: str = "INFO"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        # env var names are matched case-insensitively
        case_sensitive=False,
        # allow extra env vars without error
        extra="ignore",
    )

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the singleton Settings instance (cached after first call)."""
    return Settings()


# Module-level singleton for convenient import:  from config import settings
settings = get_settings()
