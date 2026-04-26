"""
main.py — FastAPI application entry point.

Startup sequence:
  1. configure_logging()   — structured logging (console / JSON)
  2. init_db()             — create tables if they don't exist
  3. register middleware   — CORS, request-ID injection
  4. register routers      — all API route groups
  5. register error handlers
"""
from __future__ import annotations
import uuid
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from core.config import settings
from core.logging import configure_logging, get_logger
from core.exceptions import register_exception_handlers
from db.session import init_db, check_db_health
from api.routes import auth, transactions, analytics, chat
from api.routes import subscriptions, financial_insights, predictions
from api.routes import classify, health_score, fraud
from api.routes import insights_v2 as insights

# ── Logging must be configured before any log calls ───────────────────────────
configure_logging()
log = get_logger(__name__)


# ── Lifespan ──────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Runs once on startup and once on shutdown.
    Startup:  initialise database tables, log config summary.
    Shutdown: log graceful shutdown.
    """
    log.info(
        "app.startup",
        name=settings.app_name,
        version=settings.app_version,
        env=settings.app_env,
        debug=settings.debug,
    )
    await init_db()
    log.info("app.startup", message="Database ready.")
    yield
    log.info("app.shutdown", message="Shutting down gracefully.")


# ── Application factory ───────────────────────────────────────────────────────

def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "AI-powered personal finance operating system. "
            "Analyse spending, predict balances, and chat with your money."
        ),
        docs_url="/docs" if not settings.is_production else None,
        redoc_url="/redoc" if not settings.is_production else None,
        lifespan=lifespan,
    )

    # ── Middleware ─────────────────────────────────────────────────────────────

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "X-Process-Time"],
    )

    @app.middleware("http")
    async def request_id_and_timing(request: Request, call_next):
        """Attach a unique request ID and log response time on every request."""
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())[:8]
        start = time.monotonic()

        response = await call_next(request)

        duration_ms = round((time.monotonic() - start) * 1000, 2)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Process-Time"] = f"{duration_ms}ms"

        log.info(
            "http.request",
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            duration_ms=duration_ms,
            request_id=request_id,
        )
        return response

    # ── Exception handlers ─────────────────────────────────────────────────────
    register_exception_handlers(app)

    # ── Routers ────────────────────────────────────────────────────────────────
    app.include_router(auth.router)
    app.include_router(transactions.router)
    app.include_router(analytics.router)
    app.include_router(insights.router)
    app.include_router(chat.router)
    app.include_router(subscriptions.router)
    app.include_router(financial_insights.router)
    app.include_router(predictions.router)
    app.include_router(classify.router)
    app.include_router(health_score.router)
    app.include_router(fraud.router)

    # ── Health & meta routes ───────────────────────────────────────────────────

    @app.get("/", tags=["Meta"], summary="Root")
    async def root():
        return {
            "app": settings.app_name,
            "version": settings.app_version,
            "env": settings.app_env,
            "docs": "/docs",
        }

    @app.get("/health", tags=["Meta"], summary="Health check")
    async def health():
        """
        Liveness + readiness probe.
        Checks both application state and database connectivity.
        Used by Docker, Kubernetes, and Render health checks.
        """
        db_health = await check_db_health()
        overall = "healthy" if db_health["status"] == "ok" else "degraded"
        status_code = 200 if overall == "healthy" else 503
        return JSONResponse(
            status_code=status_code,
            content={
                "status": overall,
                "version": settings.app_version,
                "database": db_health,
            },
        )

    @app.get("/info", tags=["Meta"], summary="App info")
    async def info():
        """Non-sensitive runtime information for debugging."""
        return {
            "app": settings.app_name,
            "version": settings.app_version,
            "env": settings.app_env,
            "python_version": __import__("sys").version.split()[0],
        }

    return app


# ── Instantiate the app ───────────────────────────────────────────────────────
app = create_app()
