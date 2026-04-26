"""
tests/test_transactions.py — Transaction route tests.
"""
import pytest
from httpx import AsyncClient

TXN_PAYLOAD = {
    "date":             "2024-01-15T10:00:00",
    "description":      "Swiggy Order",
    "merchant":         "Swiggy",
    "amount":           350.0,
    "transaction_type": "debit",
    "currency":         "INR",
}


@pytest.mark.asyncio
async def test_create_transaction(auth_client):
    client, _ = auth_client
    resp = await client.post("/api/transactions/", json=TXN_PAYLOAD)
    assert resp.status_code == 201
    body = resp.json()
    assert body["amount"] == 350.0
    assert body["merchant"] == "Swiggy"
    assert body["category"] == "Food"          # rule-based classifier
    assert body["ai_confidence"] > 0


@pytest.mark.asyncio
async def test_create_transaction_with_explicit_category(auth_client):
    client, _ = auth_client
    payload = {**TXN_PAYLOAD, "category": "Shopping"}
    resp = await client.post("/api/transactions/", json=payload)
    assert resp.status_code == 201
    assert resp.json()["category"] == "Shopping"


@pytest.mark.asyncio
async def test_list_transactions_paginated(auth_client):
    client, _ = auth_client
    # Insert 3 transactions
    for i in range(3):
        await client.post("/api/transactions/", json={**TXN_PAYLOAD, "amount": float(100 + i)})

    resp = await client.get("/api/transactions/?page=1&page_size=2")
    assert resp.status_code == 200
    body = resp.json()
    assert "items" in body
    assert "total" in body
    assert body["page_size"] == 2


@pytest.mark.asyncio
async def test_list_transactions_filter_by_category(auth_client):
    client, _ = auth_client
    await client.post("/api/transactions/", json={**TXN_PAYLOAD, "category": "Shopping", "merchant": "Amazon"})
    await client.post("/api/transactions/", json={**TXN_PAYLOAD, "category": "Food",     "merchant": "Zomato"})

    resp = await client.get("/api/transactions/?category=Shopping")
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert all(i["category"] == "Shopping" for i in items)


@pytest.mark.asyncio
async def test_get_transaction_by_id(auth_client):
    client, _ = auth_client
    create_resp = await client.post("/api/transactions/", json=TXN_PAYLOAD)
    txn_id = create_resp.json()["id"]

    resp = await client.get(f"/api/transactions/{txn_id}")
    assert resp.status_code == 200
    assert resp.json()["id"] == txn_id


@pytest.mark.asyncio
async def test_get_transaction_not_found(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/transactions/999999")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_patch_transaction(auth_client):
    client, _ = auth_client
    create_resp = await client.post("/api/transactions/", json=TXN_PAYLOAD)
    txn_id = create_resp.json()["id"]

    resp = await client.patch(f"/api/transactions/{txn_id}", json={"notes": "Work lunch"})
    assert resp.status_code == 200
    assert resp.json()["notes"] == "Work lunch"


@pytest.mark.asyncio
async def test_delete_transaction(auth_client):
    client, _ = auth_client
    create_resp = await client.post("/api/transactions/", json=TXN_PAYLOAD)
    txn_id = create_resp.json()["id"]

    del_resp = await client.delete(f"/api/transactions/{txn_id}")
    assert del_resp.status_code == 204

    get_resp = await client.get(f"/api/transactions/{txn_id}")
    assert get_resp.status_code == 404


@pytest.mark.asyncio
async def test_bulk_delete(auth_client):
    client, _ = auth_client
    ids = []
    for _ in range(3):
        r = await client.post("/api/transactions/", json=TXN_PAYLOAD)
        ids.append(r.json()["id"])

    resp = await client.request("DELETE", "/api/transactions/", json={"ids": ids})
    assert resp.status_code == 200
    assert "Deleted 3" in resp.json()["message"]


@pytest.mark.asyncio
async def test_transaction_stats_summary(auth_client):
    client, _ = auth_client
    await client.post("/api/transactions/", json=TXN_PAYLOAD)
    await client.post("/api/transactions/", json={**TXN_PAYLOAD, "transaction_type": "credit", "amount": 80000})

    resp = await client.get("/api/transactions/stats/summary")
    assert resp.status_code == 200
    body = resp.json()
    assert "total_transactions" in body
    assert body["total_debit"] >= 350.0
    assert body["total_credit"] >= 80000.0


@pytest.mark.asyncio
async def test_upload_csv(auth_client):
    client, _ = auth_client
    csv_content = (
        "date,description,merchant,amount,transaction_type\n"
        "2024-01-01,Netflix,Netflix,649,debit\n"
        "2024-01-05,Salary,Employer,85000,credit\n"
        "invalid-row,,,abc,debit\n"
    )
    files = {"file": ("test.csv", csv_content.encode(), "text/csv")}
    resp  = await client.post("/api/transactions/upload-csv", files=files)
    assert resp.status_code == 200
    body = resp.json()
    assert body["inserted"] == 2
    assert body["skipped"]  == 1


@pytest.mark.asyncio
async def test_upload_non_csv_rejected(auth_client):
    client, _ = auth_client
    files = {"file": ("data.xlsx", b"binary", "application/octet-stream")}
    resp  = await client.post("/api/transactions/upload-csv", files=files)
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_cannot_access_other_users_transaction(auth_client, client):
    # Create transaction as auth_client user
    auth, _ = auth_client
    create_resp = await auth.post("/api/transactions/", json=TXN_PAYLOAD)
    txn_id = create_resp.json()["id"]

    # Register a second user and try to access it
    await client.post("/api/auth/signup", json={
        "email": "other@test.com", "username": "otheruser",
        "password": "password123", "monthly_income": 0,
    })
    login_resp = await client.post("/api/auth/login", json={
        "email": "other@test.com", "password": "password123",
    })
    token = login_resp.json()["access_token"]
    client.headers["Authorization"] = f"Bearer {token}"

    resp = await client.get(f"/api/transactions/{txn_id}")
    assert resp.status_code == 404
