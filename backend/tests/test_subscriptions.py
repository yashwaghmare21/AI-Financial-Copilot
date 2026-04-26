"""
tests/test_subscriptions.py — Subscription and analytics route tests.
"""
import pytest
from httpx import AsyncClient

TXN_BASE = {
    "date": "2024-01-15T10:00:00",
    "description": "Netflix",
    "merchant": "Netflix",
    "amount": 649.0,
    "transaction_type": "debit",
    "currency": "INR",
}

SUB_PAYLOAD = {
    "merchant":      "Netflix",
    "display_name":  "Netflix Premium",
    "amount":        649.0,
    "currency":      "INR",
    "billing_cycle": "monthly",
    "category":      "Entertainment",
}


# ─────────────────── Subscription CRUD ───────────────────────────────────────

@pytest.mark.asyncio
async def test_create_subscription(auth_client):
    client, _ = auth_client
    resp = await client.post("/api/subscriptions/", json=SUB_PAYLOAD)
    assert resp.status_code == 201
    body = resp.json()
    assert body["merchant"] == "Netflix"
    assert body["monthly_equivalent"] == 649.0
    assert body["is_confirmed"] is True


@pytest.mark.asyncio
async def test_list_subscriptions(auth_client):
    client, _ = auth_client
    await client.post("/api/subscriptions/", json=SUB_PAYLOAD)
    await client.post("/api/subscriptions/", json={**SUB_PAYLOAD, "merchant": "Spotify", "amount": 119})

    resp = await client.get("/api/subscriptions/")
    assert resp.status_code == 200
    assert len(resp.json()) >= 2


@pytest.mark.asyncio
async def test_subscription_summary(auth_client):
    client, _ = auth_client
    await client.post("/api/subscriptions/", json=SUB_PAYLOAD)

    resp = await client.get("/api/subscriptions/summary")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_subscriptions"] >= 1
    assert body["total_monthly_cost"] >= 649.0
    assert "items" in body


@pytest.mark.asyncio
async def test_update_subscription(auth_client):
    client, _ = auth_client
    create_resp = await client.post("/api/subscriptions/", json=SUB_PAYLOAD)
    sub_id = create_resp.json()["id"]

    resp = await client.patch(f"/api/subscriptions/{sub_id}", json={"amount": 799.0})
    assert resp.status_code == 200
    assert resp.json()["amount"] == 799.0
    assert resp.json()["monthly_equivalent"] == 799.0


@pytest.mark.asyncio
async def test_cancel_subscription(auth_client):
    client, _ = auth_client
    create_resp = await client.post("/api/subscriptions/", json=SUB_PAYLOAD)
    sub_id = create_resp.json()["id"]

    resp = await client.post(f"/api/subscriptions/{sub_id}/cancel")
    assert resp.status_code == 200
    body = resp.json()
    assert body["is_cancelled"] is True
    assert body["is_active"] is False
    assert body["cancelled_at"] is not None


@pytest.mark.asyncio
async def test_cancel_already_cancelled(auth_client):
    client, _ = auth_client
    create_resp = await client.post("/api/subscriptions/", json=SUB_PAYLOAD)
    sub_id = create_resp.json()["id"]
    await client.post(f"/api/subscriptions/{sub_id}/cancel")

    resp = await client.post(f"/api/subscriptions/{sub_id}/cancel")
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_delete_subscription(auth_client):
    client, _ = auth_client
    create_resp = await client.post("/api/subscriptions/", json=SUB_PAYLOAD)
    sub_id = create_resp.json()["id"]

    del_resp = await client.delete(f"/api/subscriptions/{sub_id}")
    assert del_resp.status_code == 204

    get_resp = await client.get(f"/api/subscriptions/{sub_id}")
    assert get_resp.status_code == 404


@pytest.mark.asyncio
async def test_quarterly_billing_cycle_monthly_equivalent(auth_client):
    client, _ = auth_client
    resp = await client.post("/api/subscriptions/", json={
        **SUB_PAYLOAD, "billing_cycle": "quarterly", "amount": 999.0
    })
    assert resp.status_code == 201
    # 999 / 3 = 333
    assert abs(resp.json()["monthly_equivalent"] - 333.0) < 1.0


@pytest.mark.asyncio
async def test_sync_subscriptions(auth_client):
    client, _ = auth_client
    # Insert enough recurring transactions for detection
    for month in range(1, 4):
        await client.post("/api/transactions/", json={
            **TXN_BASE,
            "date": f"2024-0{month}-15T10:00:00",
        })

    resp = await client.post("/api/subscriptions/sync")
    assert resp.status_code == 200
    body = resp.json()
    assert "created" in body
    assert "total_detected" in body


# ─────────────────── Analytics ───────────────────────────────────────────────

@pytest.mark.asyncio
async def test_analytics_summary_empty(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/analytics/summary")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_spent"] == 0
    assert body["category_breakdown"] == []


@pytest.mark.asyncio
async def test_analytics_summary_with_data(auth_client):
    client, _ = auth_client
    await client.post("/api/transactions/", json=TXN_BASE)
    await client.post("/api/transactions/", json={
        **TXN_BASE, "merchant": "Zomato", "description": "Zomato Order", "amount": 350.0
    })
    await client.post("/api/transactions/", json={
        **TXN_BASE, "transaction_type": "credit", "amount": 80000.0,
        "description": "Salary", "merchant": "Employer",
    })

    resp = await client.get("/api/analytics/summary")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_spent"] == pytest.approx(649.0 + 350.0)
    assert body["total_income"] == pytest.approx(80000.0)
    assert body["transaction_count"] == 3
    assert len(body["category_breakdown"]) > 0


@pytest.mark.asyncio
async def test_health_score_returns_valid_structure(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/analytics/health-score")
    assert resp.status_code == 200
    body = resp.json()
    assert 0 <= body["score"] <= 100
    assert body["grade"] in ("A", "B", "C", "D", "F")
    assert "breakdown" in body
    assert isinstance(body["suggestions"], list)
    assert "computed_at" in body


@pytest.mark.asyncio
async def test_analytics_insights_returns_list(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/analytics/insights")
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


@pytest.mark.asyncio
async def test_analytics_predictions_returns_list(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/analytics/predictions?days=7")
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body, list)
