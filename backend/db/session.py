"""
db/session.py — Async SQLAlchemy engine, session factory, and database utilities.

Key responsibilities:
  • create_async_engine  — single shared engine (connection pool)
  • AsyncSessionLocal    — session factory for dependency injection
  • Base                 — declarative base for all ORM models
  • get_db()             — FastAPI dependency that yields a session
  • init_db()            — creates tables on startup (dev/test only)
  • check_db_health()    — liveness probe used by /health endpoint
"""
from __future__ import annotations
import time
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from sqlalchemy import text, event
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import AsyncAdaptedQueuePool

from core.config import settings
from core.logging import get_logger

log = get_logger(__name__)


# ── Engine ────────────────────────────────────────────────────────────────────

engine = create_async_engine(
    settings.database_url,
    echo=settings.db_echo_sql,
    poolclass=AsyncAdaptedQueuePool,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    pool_pre_ping=True,        # verify connections before use
    pool_recycle=3600,         # recycle connections every hour
    connect_args={
        "server_settings": {
            "application_name": settings.app_name,
        }
    },
)


# ── Session factory ───────────────────────────────────────────────────────────

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,    # keep objects usable after commit
    autoflush=True,
    autocommit=False,
)


# ── Declarative base ──────────────────────────────────────────────────────────

class Base(DeclarativeBase):
    """
    Shared base for all ORM models.

    Subclass this in every model file:
        class User(Base):
            __tablename__ = "users"
            ...
    """
    pass


# ── FastAPI dependency ────────────────────────────────────────────────────────

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency — yields a database session per request.

    Usage:
        @router.get("/")
        async def endpoint(db: AsyncSession = Depends(get_db)):
            ...

    Automatically commits on success, rolls back on exception.
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


# ── Context-manager variant (for scripts / background tasks) ──────────────────

@asynccontextmanager
async def get_db_context() -> AsyncGenerator[AsyncSession, None]:
    """
    Use outside of FastAPI request scope — e.g. in CLI scripts or
    background workers:

        async with get_db_context() as db:
            result = await db.execute(select(User))
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


# ── Startup helpers ───────────────────────────────────────────────────────────

async def init_db() -> None:
    """
    Create all tables defined in ORM models.
    Should be called on application startup in development/testing.
    In production, use Alembic migrations instead.
    """
    # Import ALL models to register them with Base.metadata before create_all
    import models  # noqa: F401 — triggers models/__init__.py which imports all 5 models

    log.info("db.init", message="Creating database tables…")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    log.info("db.init", message="Database tables ready.")


async def drop_db() -> None:
    """
    Drop all tables — used in test teardown only.
    Never call this in production.
    """
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    log.warning("db.drop", message="All tables dropped.")


# ── Health check ──────────────────────────────────────────────────────────────

async def check_db_health() -> dict:
    """
    Execute a lightweight query to verify database connectivity.
    Returns a dict consumed by the /health endpoint.
    """
    start = time.monotonic()
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
        latency_ms = round((time.monotonic() - start) * 1000, 2)
        return {"status": "ok", "latency_ms": latency_ms}
    except Exception as exc:
        log.error("db.health_check_failed", error=str(exc))
        return {"status": "error", "error": str(exc)}


# ── Pool event logging ────────────────────────────────────────────────────────

@event.listens_for(engine.sync_engine, "connect")
def on_connect(dbapi_connection, connection_record):  # noqa: ANN001
    log.debug("db.pool", event="connect")


@event.listens_for(engine.sync_engine, "checkout")
def on_checkout(dbapi_connection, connection_record, connection_proxy):  # noqa: ANN001
    log.debug("db.pool", event="checkout")
