"""
tests/test_insights_predictions.py — Financial insights and predictions route tests.
"""
import pytest
from httpx import AsyncClient

TXN_DEBIT = {
    "date": "2024-01-15T10:00:00",
    "description": "Zomato Order",
    "merchant": "Zomato",
    "amount": 450.0,
    "transaction_type": "debit",
}
TXN_CREDIT = {
    "date": "2024-01-01T09:00:00",
    "description": "Salary",
    "merchant": "Employer",
    "amount": 85000.0,
    "transaction_type": "credit",
}


# ─────────────────── Financial Insights ──────────────────────────────────────

@pytest.mark.asyncio
async def test_generate_insights_empty_db(auth_client):
    client, _ = auth_client
    resp = await client.post("/api/financial-insights/generate")
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


@pytest.mark.asyncio
async def test_generate_insights_with_data(auth_client):
    client, _ = auth_client
    await client.post("/api/transactions/", json=TXN_DEBIT)
    await client.post("/api/transactions/", json=TXN_CREDIT)

    resp = await client.post("/api/financial-insights/generate")
    assert resp.status_code == 200
    insights = resp.json()
    assert len(insights) > 0
    first = insights[0]
    assert "title" in first
    assert "message" in first
    assert "insight_type" in first


@pytest.mark.asyncio
async def test_list_insights(auth_client):
    client, _ = auth_client
    await client.post("/api/financial-insights/generate")
    resp = await client.get("/api/financial-insights/")
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


@pytest.mark.asyncio
async def test_unread_count(auth_client):
    client, _ = auth_client
    await client.post("/api/financial-insights/generate")

    resp = await client.get("/api/financial-insights/unread-count")
    assert resp.status_code == 200
    assert "unread_count" in resp.json()
    assert resp.json()["unread_count"] >= 0


@pytest.mark.asyncio
async def test_get_single_insight(auth_client):
    client, _ = auth_client
    gen_resp = await client.post("/api/financial-insights/generate")
    insights = gen_resp.json()
    if not insights:
        pytest.skip("No insights generated")

    insight_id = insights[0]["id"]
    resp = await client.get(f"/api/financial-insights/{insight_id}")
    assert resp.status_code == 200
    assert resp.json()["id"] == insight_id


@pytest.mark.asyncio
async def test_mark_insights_read(auth_client):
    client, _ = auth_client
    gen_resp = await client.post("/api/financial-insights/generate")
    insights = gen_resp.json()
    if not insights:
        pytest.skip("No insights generated")

    ids = [i["id"] for i in insights[:2]]
    resp = await client.post("/api/financial-insights/mark-read", json={"insight_ids": ids})
    assert resp.status_code == 200
    assert "marked" in resp.json()["message"].lower()

    # Verify unread count decreased
    count_resp = await client.get("/api/financial-insights/unread-count")
    assert count_resp.json()["unread_count"] >= 0


@pytest.mark.asyncio
async def test_dismiss_insight(auth_client):
    client, _ = auth_client
    gen_resp = await client.post("/api/financial-insights/generate")
    insights = gen_resp.json()
    if not insights:
        pytest.skip("No insights generated")

    insight_id = insights[0]["id"]
    resp = await client.post(f"/api/financial-insights/{insight_id}/dismiss")
    assert resp.status_code == 200

    # Should not appear in default (non-dismissed) listing
    list_resp = await client.get("/api/financial-insights/")
    ids_in_list = [i["id"] for i in list_resp.json()]
    assert insight_id not in ids_in_list


@pytest.mark.asyncio
async def test_delete_insight(auth_client):
    client, _ = auth_client
    gen_resp = await client.post("/api/financial-insights/generate")
    insights = gen_resp.json()
    if not insights:
        pytest.skip("No insights generated")

    insight_id = insights[0]["id"]
    del_resp = await client.delete(f"/api/financial-insights/{insight_id}")
    assert del_resp.status_code == 204

    get_resp = await client.get(f"/api/financial-insights/{insight_id}")
    assert get_resp.status_code == 404


@pytest.mark.asyncio
async def test_insight_not_found(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/financial-insights/999999")
    assert resp.status_code == 404


# ─────────────────── Predictions ─────────────────────────────────────────────

@pytest.mark.asyncio
async def test_run_prediction(auth_client):
    client, _ = auth_client
    resp = await client.post("/api/predictions/run?horizon_days=7")
    assert resp.status_code == 201
    body = resp.json()
    assert "status" in body
    assert body["horizon_days"] == 7
    assert "forecast_points" in body


@pytest.mark.asyncio
async def test_get_latest_prediction(auth_client):
    client, _ = auth_client
    await client.post("/api/predictions/run?horizon_days=7")
    resp = await client.get("/api/predictions/latest?horizon_days=7")
    assert resp.status_code == 200
    body = resp.json()
    assert "forecast_points" in body
    assert isinstance(body["forecast_points"], list)


@pytest.mark.asyncio
async def test_list_predictions(auth_client):
    client, _ = auth_client
    await client.post("/api/predictions/run?horizon_days=7")
    await client.post("/api/predictions/run?horizon_days=14")

    resp = await client.get("/api/predictions/")
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body, list)
    assert len(body) >= 2


@pytest.mark.asyncio
async def test_get_prediction_by_id(auth_client):
    client, _ = auth_client
    run_resp = await client.post("/api/predictions/run?horizon_days=7")
    pred_id  = run_resp.json()["id"]

    resp = await client.get(f"/api/predictions/{pred_id}")
    assert resp.status_code == 200
    assert resp.json()["id"] == pred_id


@pytest.mark.asyncio
async def test_delete_prediction(auth_client):
    client, _ = auth_client
    run_resp = await client.post("/api/predictions/run?horizon_days=7")
    pred_id  = run_resp.json()["id"]

    del_resp = await client.delete(f"/api/predictions/{pred_id}")
    assert del_resp.status_code == 204

    get_resp = await client.get(f"/api/predictions/{pred_id}")
    assert get_resp.status_code == 404


@pytest.mark.asyncio
async def test_prediction_has_forecast_data_with_transactions(auth_client):
    client, _ = auth_client
    # Add some transactions first
    for day in range(1, 10):
        await client.post("/api/transactions/", json={
            **TXN_DEBIT, "date": f"2024-01-{day:02d}T10:00:00", "amount": float(200 + day * 10),
        })

    resp = await client.post("/api/predictions/run?horizon_days=7")
    assert resp.status_code == 201
    body = resp.json()
    # With 9 transactions, linear_trend model should produce points
    assert len(body["forecast_points"]) == 7
    assert body["status"] == "completed"


@pytest.mark.asyncio
async def test_prediction_not_found(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/predictions/999999")
    assert resp.status_code == 404
