"""
tests/test_config.py — Settings validation and environment guard tests.
"""
import pytest
from pydantic import ValidationError


def test_settings_defaults():
    from core.config import settings
    assert settings.app_name == "AI Financial Copilot v2"
    assert settings.algorithm == "HS256"
    assert settings.access_token_expire_minutes > 0
    assert "localhost" in settings.database_url or "postgres" in settings.database_url


def test_settings_sync_db_url():
    from core.config import settings
    sync_url = settings.sync_database_url
    assert "asyncpg" not in sync_url
    assert "psycopg2" in sync_url


def test_production_weak_secret_raises():
    """Settings should reject a short secret key in production mode."""
    from core.config import Settings
    with pytest.raises((ValidationError, ValueError)):
        Settings(
            app_env="production",
            secret_key="short",
            debug=False,
            database_url="postgresql+asyncpg://u:p@h/db",
        )


def test_production_debug_true_raises():
    """debug=True must be disallowed in production."""
    from core.config import Settings
    with pytest.raises((ValidationError, ValueError)):
        Settings(
            app_env="production",
            secret_key="a" * 33,
            debug=True,
            database_url="postgresql+asyncpg://u:p@h/db",
        )


def test_development_allows_weak_secret():
    """No error expected in development mode with a weak key."""
    from core.config import Settings
    s = Settings(
        app_env="development",
        secret_key="weak",
        debug=True,
        database_url="postgresql+asyncpg://u:p@h/db",
    )
    assert s.app_env == "development"
