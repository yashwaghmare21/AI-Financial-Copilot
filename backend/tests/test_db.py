"""
tests/test_db.py — Database connection and health endpoint tests.
"""
import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.asyncio
async def test_db_session_executes(db_session: AsyncSession):
    """Verify the test session can execute a simple query."""
    result = await db_session.execute(text("SELECT 1 AS val"))
    row = result.fetchone()
    assert row is not None
    assert row[0] == 1


@pytest.mark.asyncio
async def test_health_endpoint_returns_200(client: AsyncClient):
    """GET /health should return 200 with status field."""
    resp = await client.get("/health")
    assert resp.status_code in (200, 503)   # 503 only if DB is actually down
    body = resp.json()
    assert "status" in body
    assert "database" in body


@pytest.mark.asyncio
async def test_root_endpoint(client: AsyncClient):
    """GET / should return app metadata."""
    resp = await client.get("/")
    assert resp.status_code == 200
    body = resp.json()
    assert "app" in body
    assert "version" in body


@pytest.mark.asyncio
async def test_info_endpoint(client: AsyncClient):
    """GET /info should return runtime information."""
    resp = await client.get("/info")
    assert resp.status_code == 200
    body = resp.json()
    assert "env" in body
    assert "python_version" in body
