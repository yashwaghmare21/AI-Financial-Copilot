"""
core/config.py — App-wide settings loaded from environment variables.

All values can be overridden via a .env file or real environment variables.
See .env.example for the full list of supported keys.
"""
from __future__ import annotations
from functools import lru_cache
from typing import Literal
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",          # silently ignore unknown env vars
    )

    # ── Application ───────────────────────────────────────────────────────────
    app_name: str  = "AI Financial Copilot v2"
    app_version: str = "2.0.0"
    app_env: Literal["development", "staging", "production"] = "development"
    debug: bool = True

    # ── Database ──────────────────────────────────────────────────────────────
    database_url: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5432/finance_copilot",
        description="Async SQLAlchemy URL — must use asyncpg driver.",
    )
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_echo_sql: bool = False    # log raw SQL; auto-enabled in debug mode

    # ── JWT Authentication ────────────────────────────────────────────────────
    secret_key: str = Field(
        default="CHANGE_ME_IN_PRODUCTION_USE_openssl_rand_hex_32",
        description="HS256 signing key — must be ≥32 chars in production.",
    )
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 7

    # ── Rate limiting ─────────────────────────────────────────────────────────
    # Max failed login attempts before temporary lockout
    max_login_attempts: int = 5
    login_lockout_minutes: int = 15

    # ── AI / LLM ─────────────────────────────────────────────────────────────
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    llm_model: str = "claude-sonnet-4-20250514"
    llm_max_tokens: int = 512

    # ── CORS ──────────────────────────────────────────────────────────────────
    allowed_origins: list[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]

    # ── Logging ───────────────────────────────────────────────────────────────
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_json: bool = False       # set True in production for structured logs

    # ── Derived / computed ────────────────────────────────────────────────────
    @field_validator("secret_key")
    @classmethod
    def secret_key_strength(cls, v: str, info) -> str:
        # Enforce a minimum length only in non-development envs
        # (checked at model level below)
        return v

    @model_validator(mode="after")
    def enforce_production_rules(self) -> "Settings":
        if self.app_env == "production":
            if len(self.secret_key) < 32:
                raise ValueError("secret_key must be ≥32 characters in production")
            if "CHANGE_ME" in self.secret_key:
                raise ValueError("secret_key must be changed before deploying to production")
        if self.debug and self.app_env == "production":
            raise ValueError("debug must be False in production")
        # Auto-enable SQL echo in debug mode unless explicitly set
        if self.debug and not self.db_echo_sql:
            object.__setattr__(self, "db_echo_sql", False)   # keep False by default
        return self

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def sync_database_url(self) -> str:
        """Synchronous DB URL for Alembic migrations (uses psycopg2)."""
        return self.database_url.replace(
            "postgresql+asyncpg://", "postgresql+psycopg2://"
        )


@lru_cache()
def get_settings() -> Settings:
    """Cached singleton — call get_settings() anywhere to access config."""
    return Settings()


# Module-level convenience alias
settings = get_settings()
