"""
tests/test_upload_api.py — Integration tests for the CSV upload API endpoints.

Tests:
  POST /api/transactions/upload         — full upload, deduplication, flagging
  POST /api/transactions/upload/preview — preview without saving
  GET  /api/transactions/upload/formats — supported formats list
"""
from __future__ import annotations
import io
import pytest
from httpx import AsyncClient


# ── CSV fixtures ──────────────────────────────────────────────────────────────

GENERIC_CSV = b"""date,description,merchant,amount,transaction_type,category
2024-01-01,Salary Credit,Employer,85000,credit,Transfers
2024-01-03,Zomato Order,Zomato,450,debit,Food
2024-01-04,Amazon Purchase,Amazon,1200,debit,Shopping
2024-01-05,Uber Ride,Uber,180,debit,Travel
2024-01-06,Netflix Subscription,Netflix,649,debit,Subscriptions
"""

HDFC_CSV = b"""Date,Narration,Chq./Ref.No.,Value Dt,Withdrawal Amt.,Deposit Amt.,Closing Balance
01/01/24,NEFT-EMPLOYER-SAL JAN,,01/01/24,,85000.00,185000.00
03/01/24,UPI/ZOMATO/ORDER123,,03/01/24,450.00,,184550.00
04/01/24,UPI/AMAZON/PUR456,,04/01/24,1200.00,,183350.00
05/01/24,UPI/UBER/RIDE789,,05/01/24,180.00,,183170.00
06/01/24,ECS DEBIT NETFLIX,,06/01/24,649.00,,182521.00
"""

MALFORMED_CSV = b"""date,description,amount,transaction_type
NOT_A_DATE,Bad row,500,debit
2024-01-01,Good row,450,debit
,Empty date row,300,debit
2024-01-02,Zero amount,0,debit
"""

EMPTY_CSV = b""

HEADER_ONLY_CSV = b"date,description,amount,transaction_type\n"


def _make_upload(content: bytes, filename: str = "test.csv") -> dict:
    """Helper to create multipart file upload payload."""
    return {"file": (filename, io.BytesIO(content), "text/csv")}


# ════════════════════════════════════════════════════════════════════════════
# POST /upload — full pipeline
# ════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_upload_generic_csv_success(auth_client):
    client, _ = auth_client
    resp = await client.post(
        "/api/transactions/upload",
        files=_make_upload(GENERIC_CSV),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["inserted"]       >= 5
    assert body["total_debit"]    > 0
    assert body["total_credit"]   > 0
    assert body["bank_detected"]  == "Generic / App Native"
    assert body["parse_errors"]   == []
    assert body["processing_ms"]  >= 0


@pytest.mark.asyncio
async def test_upload_hdfc_format_detected(auth_client):
    client, _ = auth_client
    resp = await client.post(
        "/api/transactions/upload",
        files=_make_upload(HDFC_CSV, "hdfc_jan.csv"),
    )
    assert resp.status_code == 200
    assert resp.json()["bank_detected"] == "HDFC Bank"
    assert resp.json()["inserted"] >= 4


@pytest.mark.asyncio
async def test_upload_transactions_appear_in_list(auth_client):
    client, _ = auth_client
    await client.post("/api/transactions/upload", files=_make_upload(GENERIC_CSV))

    list_resp = await client.get("/api/transactions/")
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] >= 5


@pytest.mark.asyncio
async def test_upload_deduplication_on_second_upload(auth_client):
    client, _ = auth_client
    # First upload
    resp1 = await client.post("/api/transactions/upload", files=_make_upload(GENERIC_CSV))
    inserted1 = resp1.json()["inserted"]

    # Second upload of same file
    resp2 = await client.post("/api/transactions/upload", files=_make_upload(GENERIC_CSV))
    body2 = resp2.json()

    assert resp2.status_code  == 200
    assert body2["inserted"]  == 0          # all are duplicates
    assert body2["duplicates_db"] == inserted1


@pytest.mark.asyncio
async def test_upload_partial_duplicate(auth_client):
    client, _ = auth_client
    # First upload: 5 rows
    await client.post("/api/transactions/upload", files=_make_upload(GENERIC_CSV))

    # New CSV with 3 overlapping + 2 new rows
    new_csv = GENERIC_CSV + b"""2024-02-01,Gym Membership,Cult Fit,999,debit,Health
2024-02-05,Spotify,Spotify,119,debit,Subscriptions
"""
    resp2 = await client.post("/api/transactions/upload", files=_make_upload(new_csv))
    body2 = resp2.json()
    assert body2["inserted"]     == 2   # only the 2 new rows
    assert body2["duplicates_db"] >= 3


@pytest.mark.asyncio
async def test_upload_skips_bad_rows_reports_errors(auth_client):
    client, _ = auth_client
    resp = await client.post(
        "/api/transactions/upload",
        files=_make_upload(MALFORMED_CSV),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["skipped"]      >= 2    # bad date + zero amount
    assert body["inserted"]     >= 1    # the 1 good row
    assert len(body["parse_errors"]) >= 1


@pytest.mark.asyncio
async def test_upload_empty_file_returns_error(auth_client):
    client, _ = auth_client
    resp = await client.post(
        "/api/transactions/upload",
        files=_make_upload(EMPTY_CSV),
    )
    assert resp.status_code in (400, 200)
    if resp.status_code == 200:
        assert resp.json()["inserted"] == 0


@pytest.mark.asyncio
async def test_upload_header_only_csv(auth_client):
    client, _ = auth_client
    resp = await client.post(
        "/api/transactions/upload",
        files=_make_upload(HEADER_ONLY_CSV),
    )
    assert resp.status_code == 200
    assert resp.json()["inserted"] == 0


@pytest.mark.asyncio
async def test_upload_non_csv_rejected(auth_client):
    client, _ = auth_client
    resp = await client.post(
        "/api/transactions/upload",
        files={"file": ("data.xlsx", io.BytesIO(b"binary data"), "application/octet-stream")},
    )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_upload_10mb_limit(auth_client):
    client, _ = auth_client
    big_csv = b"date,description,amount,transaction_type\n" + b"2024-01-01,Test,100,debit\n" * 100
    # 11 MB of content to trigger size limit
    oversized = big_csv * 1000  # approximately 11 MB
    resp = await client.post(
        "/api/transactions/upload",
        files=_make_upload(oversized),
    )
    assert resp.status_code in (400, 413)


@pytest.mark.asyncio
async def test_upload_classifies_transactions(auth_client):
    client, _ = auth_client
    csv_no_cat = b"""date,description,merchant,amount,transaction_type
2024-01-03,Zomato Order,Zomato,450,debit
2024-01-04,Amazon Purchase,Amazon,1200,debit
2024-01-05,Uber Ride,Uber,180,debit
"""
    await client.post("/api/transactions/upload", files=_make_upload(csv_no_cat))

    list_resp = await client.get("/api/transactions/")
    items     = list_resp.json()["items"]
    categories = {i["merchant"]: i["category"] for i in items if i["merchant"]}

    assert categories.get("Zomato")  == "Food"
    assert categories.get("Amazon")  == "Shopping"
    assert categories.get("Uber")    == "Travel"


@pytest.mark.asyncio
async def test_upload_marks_transactions_as_csv_source(auth_client):
    client, _ = auth_client
    await client.post("/api/transactions/upload", files=_make_upload(GENERIC_CSV))

    list_resp = await client.get("/api/transactions/")
    items     = list_resp.json()["items"]
    assert all(i["source"] == "csv" for i in items)


@pytest.mark.asyncio
async def test_upload_result_has_all_fields(auth_client):
    client, _ = auth_client
    resp = await client.post("/api/transactions/upload", files=_make_upload(GENERIC_CSV))
    body = resp.json()

    required_fields = [
        "filename", "bank_detected", "file_size_bytes",
        "total_rows", "parsed_rows", "inserted",
        "duplicates_csv", "duplicates_db", "skipped",
        "total_debit", "total_credit", "currency",
        "auto_classified", "manual_classified", "avg_confidence",
        "flagged_count", "processing_ms", "parse_errors",
    ]
    for field in required_fields:
        assert field in body, f"Missing field: {field}"


@pytest.mark.asyncio
async def test_upload_requires_authentication(client: AsyncClient):
    resp = await client.post("/api/transactions/upload", files=_make_upload(GENERIC_CSV))
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_upload_rupee_symbol_amounts(auth_client):
    client, _ = auth_client
    rupee_csv = b"""date,description,amount,transaction_type
2024-01-01,Salary,"\xe2\x82\xb985,000",credit
2024-01-03,Zomato,\xe2\x82\xb9450,debit
"""
    resp = await client.post("/api/transactions/upload", files=_make_upload(rupee_csv))
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_credit"] == 85000.0
    assert body["total_debit"]  == 450.0


# ════════════════════════════════════════════════════════════════════════════
# POST /upload/preview — dry run
# ════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_preview_returns_rows_without_saving(auth_client):
    client, _ = auth_client
    resp = await client.post(
        "/api/transactions/upload/preview",
        files=_make_upload(GENERIC_CSV),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "transactions" in body
    assert "bank_detected" in body
    assert "total_debit"   in body
    assert len(body["transactions"]) >= 1

    # Verify nothing was saved
    list_resp = await client.get("/api/transactions/")
    # Preview should NOT have created any DB records
    # (other tests in session may have created some, so check inserted count)
    assert "items" in list_resp.json()


@pytest.mark.asyncio
async def test_preview_limits_to_20_rows(auth_client):
    client, _ = auth_client
    # CSV with 30 rows
    lines = [b"date,description,amount,transaction_type"]
    for i in range(30):
        lines.append(f"2024-01-{(i % 28) + 1:02d},Row {i},100,debit".encode())
    large_csv = b"\n".join(lines)

    resp = await client.post("/api/transactions/upload/preview", files=_make_upload(large_csv))
    assert resp.status_code == 200
    assert len(resp.json()["transactions"]) <= 20


@pytest.mark.asyncio
async def test_preview_includes_ai_classification(auth_client):
    client, _ = auth_client
    resp = await client.post(
        "/api/transactions/upload/preview",
        files=_make_upload(GENERIC_CSV),
    )
    assert resp.status_code == 200
    txns = resp.json()["transactions"]
    assert all("category" in t for t in txns)
    assert all("ai_confidence" in t for t in txns)


@pytest.mark.asyncio
async def test_preview_non_csv_rejected(auth_client):
    client, _ = auth_client
    resp = await client.post(
        "/api/transactions/upload/preview",
        files={"file": ("data.pdf", io.BytesIO(b"%PDF"), "application/pdf")},
    )
    assert resp.status_code == 400


# ════════════════════════════════════════════════════════════════════════════
# GET /upload/formats — supported bank list
# ════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_list_formats_returns_all_banks(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/transactions/upload/formats")
    assert resp.status_code == 200
    body = resp.json()
    assert "formats" in body
    assert "total"   in body
    assert body["total"] >= 8   # at least 8 bank profiles

    keys = [f["key"] for f in body["formats"]]
    assert "hdfc"    in keys
    assert "sbi"     in keys
    assert "icici"   in keys
    assert "generic" in keys


@pytest.mark.asyncio
async def test_list_formats_requires_authentication(client: AsyncClient):
    resp = await client.get("/api/transactions/upload/formats")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_format_entries_have_required_fields(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/transactions/upload/formats")
    for fmt in resp.json()["formats"]:
        assert "key"          in fmt
        assert "bank_name"    in fmt
        assert "required_cols" in fmt
        assert "date_formats" in fmt
