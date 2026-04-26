"""
tests/test_subscription_engine.py

Coverage
────────
  patterns   — detect_cycle, score_periodicity, amount_consistency, classify_gaps
  predictor  — predict_next_billing, detect_churn, days_until_next_charge
  detector   — detect_for_merchant, detect_all, confidence scoring, enrichment
  analyser   — analyse_portfolio, upcoming charges, alerts, tips, charts
  API routes — /detect, /portfolio, /upcoming, /alerts, /churned, /sync, CRUD
"""
from __future__ import annotations
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from services.subscription_engine.patterns import (
    detect_cycle, score_periodicity, amount_consistency, classify_gaps,
    CYCLE_WINDOWS,
)
from services.subscription_engine.predictor import (
    predict_next_billing, detect_churn, days_until_next_charge,
)
from services.subscription_engine.detector import (
    detect_all, detect_for_merchant,
    DetectedSubscription, _normalise_merchant, _enrich,
    MIN_OCCURRENCES,
)
from services.subscription_engine.analyser import analyse_portfolio
from models.transaction import Transaction, TransactionType, Category


# ── Transaction factory ───────────────────────────────────────────────────────

def _txn(
    amount:   float,
    merchant: str   = "Netflix",
    days_ago: int   = 0,
    category: str   = "Entertainment",
) -> Transaction:
    t = MagicMock(spec=Transaction)
    t.amount           = amount
    t.merchant         = merchant
    t.transaction_type = TransactionType.DEBIT
    t.category         = Category(category)
    dt = datetime.now(timezone.utc) - timedelta(days=days_ago)
    t.date             = dt
    t.id               = days_ago   # reuse days_ago as a unique id proxy
    return t


def _monthly_sub(merchant: str, amount: float, n: int, start_days_ago: int = 200) -> list[Transaction]:
    """Generate n monthly transactions spaced ~30 days apart."""
    txns = []
    for i in range(n):
        days = start_days_ago - i * 30
        txns.append(_txn(amount, merchant=merchant, days_ago=max(0, days)))
    return txns


def _weekly_sub(merchant: str, amount: float, n: int) -> list[Transaction]:
    txns = []
    for i in range(n):
        txns.append(_txn(amount, merchant=merchant, days_ago=i * 7))
    return txns


# ════════════════════════════════════════════════════════════════════════════
# patterns.py
# ════════════════════════════════════════════════════════════════════════════

class TestDetectCycle:
    def test_monthly_gaps(self):
        gaps   = [30, 29, 31, 30, 29]
        result = detect_cycle(gaps)
        assert result is not None
        assert result.cycle == "monthly"
        assert result.confidence >= 0.80

    def test_weekly_gaps(self):
        gaps   = [7, 7, 7, 6, 7]
        result = detect_cycle(gaps)
        assert result is not None
        assert result.cycle == "weekly"

    def test_quarterly_gaps(self):
        gaps   = [91, 90, 92]
        result = detect_cycle(gaps)
        assert result is not None
        assert result.cycle == "quarterly"

    def test_annual_gaps(self):
        gaps   = [365, 365, 364]
        result = detect_cycle(gaps)
        assert result is not None
        assert result.cycle == "annual"

    def test_irregular_gaps_returns_none(self):
        gaps   = [5, 40, 15, 60, 10]
        result = detect_cycle(gaps)
        assert result is None

    def test_high_cv_returns_none(self):
        gaps   = [5, 30, 60, 5, 90]
        result = detect_cycle(gaps)
        assert result is None

    def test_empty_gaps_returns_none(self):
        assert detect_cycle([]) is None

    def test_single_gap_low_confidence(self):
        result = detect_cycle([30])
        if result:
            assert result.confidence <= 0.75

    def test_two_gaps_capped_confidence(self):
        result = detect_cycle([30, 31])
        if result:
            assert result.confidence <= 0.72

    def test_very_regular_gets_high_confidence(self):
        gaps   = [30, 30, 30, 30, 30]
        result = detect_cycle(gaps)
        assert result is not None
        assert result.confidence >= 0.90

    def test_returns_monthly_multiplier(self):
        result = detect_cycle([30, 31, 29])
        assert result is not None
        assert result.monthly_multiplier == 1.0

    def test_weekly_multiplier(self):
        result = detect_cycle([7, 7, 7])
        assert result is not None
        assert abs(result.monthly_multiplier - 4.33) < 0.01


class TestScorePeriodicity:
    def test_perfect_regularity(self):
        assert score_periodicity([30, 30, 30]) == 1.0

    def test_zero_for_empty(self):
        assert score_periodicity([]) == 0.0

    def test_returns_0_to_1(self):
        for gaps in [[5, 40, 15], [7, 7, 7], [30, 29, 31]]:
            s = score_periodicity(gaps)
            assert 0.0 <= s <= 1.0

    def test_irregular_lower_than_regular(self):
        assert score_periodicity([5, 40, 15]) < score_periodicity([30, 30, 30])


class TestAmountConsistency:
    def test_identical_amounts(self):
        assert amount_consistency([649, 649, 649]) == 1.0

    def test_zero_min_returns_zero(self):
        assert amount_consistency([0, 100, 200]) == 0.0

    def test_single_amount(self):
        assert amount_consistency([500]) == 1.0

    def test_highly_variable(self):
        assert amount_consistency([100, 500, 900]) < 0.5

    def test_small_variation_high_score(self):
        score = amount_consistency([649, 649, 679])
        assert score >= 0.50


class TestClassifyGaps:
    def test_returns_all_fields(self):
        cls = classify_gaps([30, 31, 29])
        for attr in ["mean", "median", "std", "cv", "min_gap", "max_gap", "n", "cycle"]:
            assert hasattr(cls, attr)

    def test_empty_gaps(self):
        cls = classify_gaps([])
        assert cls.n == 0
        assert cls.cycle is None

    def test_cycle_detected_for_monthly(self):
        cls = classify_gaps([30, 30, 30])
        assert cls.cycle is not None


# ════════════════════════════════════════════════════════════════════════════
# predictor.py
# ════════════════════════════════════════════════════════════════════════════

class TestPredictNextBilling:
    def test_monthly_adds_30_days(self):
        last = datetime(2024, 1, 1, tzinfo=timezone.utc)
        next_d = predict_next_billing(last, "monthly", 30.0)
        assert next_d.date() == datetime(2024, 1, 31).date()

    def test_weekly_adds_7_days(self):
        last   = datetime(2024, 1, 1, tzinfo=timezone.utc)
        next_d = predict_next_billing(last, "weekly", 7.0)
        assert next_d.date() == datetime(2024, 1, 8).date()

    def test_naive_datetime_handled(self):
        last   = datetime(2024, 1, 1)   # no tzinfo
        next_d = predict_next_billing(last, "monthly", 30.0)
        assert next_d is not None

    def test_uses_avg_gap_not_canonical(self):
        last   = datetime(2024, 1, 1, tzinfo=timezone.utc)
        next_d = predict_next_billing(last, "monthly", 28.0)
        assert (next_d - last).days == 28


class TestDetectChurn:
    def test_recent_charge_not_churned(self):
        last  = datetime.now(timezone.utc) - timedelta(days=20)
        result = detect_churn(last, "monthly", 30.0)
        assert not result.is_churned

    def test_very_overdue_is_churned(self):
        last   = datetime.now(timezone.utc) - timedelta(days=80)
        result = detect_churn(last, "monthly", 30.0)
        assert result.is_churned
        assert result.days_overdue > 0

    def test_confidence_increases_with_overdue(self):
        last1  = datetime.now(timezone.utc) - timedelta(days=50)
        last2  = datetime.now(timezone.utc) - timedelta(days=120)
        r1 = detect_churn(last1, "monthly", 30.0)
        r2 = detect_churn(last2, "monthly", 30.0)
        # More overdue = higher churn confidence
        if r1.is_churned and r2.is_churned:
            assert r2.confidence >= r1.confidence

    def test_returns_expected_charge_date(self):
        last   = datetime(2024, 1, 1, tzinfo=timezone.utc)
        result = detect_churn(last, "monthly", 30.0)
        assert result.expected_charge is not None


class TestDaysUntilNextCharge:
    def test_positive_when_future(self):
        last  = datetime.now(timezone.utc) - timedelta(days=5)
        days  = days_until_next_charge(last, "monthly", 30.0)
        assert days is not None
        assert days > 0

    def test_negative_when_overdue(self):
        last  = datetime.now(timezone.utc) - timedelta(days=50)
        days  = days_until_next_charge(last, "monthly", 30.0)
        assert days is not None
        assert days < 0


# ════════════════════════════════════════════════════════════════════════════
# detector.py
# ════════════════════════════════════════════════════════════════════════════

class TestNormaliseMerchant:
    def test_lowercases(self):
        assert _normalise_merchant("NETFLIX") == "netflix"

    def test_strips_whitespace(self):
        assert _normalise_merchant("  Spotify  ") == "spotify"

    def test_removes_special_chars(self):
        assert "netflix" in _normalise_merchant("Netflix®")


class TestEnrich:
    def test_known_service_detected(self):
        result = _enrich("netflix")
        assert result["is_known_service"] is True
        assert result["category"] == "Entertainment"

    def test_unknown_merchant(self):
        result = _enrich("xyz_random_merchant_123")
        assert result["is_known_service"] is False

    def test_jio_is_bills(self):
        result = _enrich("jio")
        assert result["category"] == "Bills"


class TestDetectForMerchant:
    def test_monthly_subscription_detected(self):
        txns   = _monthly_sub("Netflix", 649, n=4)
        result = detect_for_merchant(txns)
        assert result is not None
        assert result.cycle == "monthly"
        assert result.avg_amount == 649.0

    def test_minimum_occurrences_required(self):
        txns   = _monthly_sub("Netflix", 649, n=MIN_OCCURRENCES - 1)
        result = detect_for_merchant(txns)
        assert result is None

    def test_irregular_payments_not_detected(self):
        txns = [
            _txn(649, "Netflix", days_ago=200),
            _txn(649, "Netflix", days_ago=100),
            _txn(649, "Netflix", days_ago=5),
        ]
        result = detect_for_merchant(txns)
        # Highly irregular gaps — may or may not detect
        if result:
            assert result.confidence < 0.80

    def test_credits_excluded(self):
        t = MagicMock(spec=Transaction)
        t.amount           = 649
        t.transaction_type = TransactionType.CREDIT
        t.merchant         = "Netflix"
        t.date             = datetime.now(timezone.utc)
        t.category         = Category.ENTERTAINMENT
        txns = [t] * 4
        result = detect_for_merchant(txns)
        assert result is None

    def test_high_amount_variance_rejected(self):
        # Very different amounts = not a subscription
        txns = [
            _txn(100,   "Merchant", days_ago=90),
            _txn(5000,  "Merchant", days_ago=60),
            _txn(200,   "Merchant", days_ago=30),
        ]
        result = detect_for_merchant(txns)
        # Should either not detect or detect with low confidence
        if result:
            assert result.confidence < 0.70

    def test_confidence_between_0_and_1(self):
        txns   = _monthly_sub("Netflix", 649, n=5)
        result = detect_for_merchant(txns)
        if result:
            assert 0.0 <= result.confidence <= 1.0

    def test_monthly_equivalent_set(self):
        txns   = _monthly_sub("Netflix", 649, n=4)
        result = detect_for_merchant(txns)
        assert result is not None
        assert result.monthly_equivalent == 649.0

    def test_quarterly_multiplier(self):
        txns = [
            _txn(1200, "Service", days_ago=270),
            _txn(1200, "Service", days_ago=180),
            _txn(1200, "Service", days_ago=90),
            _txn(1200, "Service", days_ago=0),
        ]
        result = detect_for_merchant(txns)
        if result and result.cycle == "quarterly":
            assert abs(result.monthly_equivalent - 400.0) < 10

    def test_known_service_boost(self):
        known   = _monthly_sub("Netflix", 649, n=3)
        unknown = _monthly_sub("XyzSrv999", 649, n=3)
        r_known   = detect_for_merchant(known)
        r_unknown = detect_for_merchant(unknown)
        if r_known and r_unknown:
            assert r_known.confidence >= r_unknown.confidence

    def test_next_billing_date_set(self):
        txns   = _monthly_sub("Netflix", 649, n=4)
        result = detect_for_merchant(txns)
        assert result is not None
        assert result.next_billing_date is not None

    def test_gap_stats_populated(self):
        txns   = _monthly_sub("Netflix", 649, n=4)
        result = detect_for_merchant(txns)
        assert result is not None
        for key in ["mean", "std", "cv", "n"]:
            assert key in result.gap_stats

    def test_weekly_subscription(self):
        txns   = _weekly_sub("Milkbasket", 150, n=6)
        result = detect_for_merchant(txns)
        if result:
            assert result.cycle == "weekly"
            assert result.monthly_equivalent > result.avg_amount


class TestDetectAll:
    def test_returns_list(self):
        txns = _monthly_sub("Netflix", 649, n=4) + _monthly_sub("Spotify", 119, n=4)
        results = detect_all(txns)
        assert isinstance(results, list)

    def test_detects_multiple_merchants(self):
        txns = (
            _monthly_sub("Netflix", 649, n=4) +
            _monthly_sub("Spotify", 119, n=4)
        )
        results = detect_all(txns)
        merchants = [r.merchant for r in results]
        assert len(set(merchants)) >= 2

    def test_sorted_by_monthly_cost(self):
        txns = (
            _monthly_sub("Netflix", 649, n=4) +
            _monthly_sub("Spotify", 119, n=4) +
            _monthly_sub("Adobe",   4999, n=4)
        )
        results = detect_all(txns)
        costs = [r.monthly_equivalent for r in results]
        assert costs == sorted(costs, reverse=True)

    def test_empty_transactions_returns_empty(self):
        assert detect_all([]) == []

    def test_single_transaction_not_detected(self):
        txns = [_txn(649, "Netflix", days_ago=30)]
        assert detect_all(txns) == []

    def test_respects_min_confidence_param(self):
        txns    = _monthly_sub("Netflix", 649, n=3)
        loose   = detect_all(txns, min_confidence=0.30)
        strict  = detect_all(txns, min_confidence=0.99)
        assert len(loose) >= len(strict)

    def test_one_time_purchases_not_detected(self):
        # Different merchants each time = no recurring pattern
        txns = [
            _txn(5000, "Amazon", days_ago=60),
            _txn(1200, "Amazon", days_ago=15),
        ]
        results = detect_all(txns)
        # Should not detect or very low confidence
        amazon_results = [r for r in results if "Amazon" in r.merchant]
        if amazon_results:
            assert amazon_results[0].confidence < 0.75


# ════════════════════════════════════════════════════════════════════════════
# analyser.py
# ════════════════════════════════════════════════════════════════════════════

def _make_detected(merchant="Netflix", amount=649, cycle="monthly", churned=False) -> DetectedSubscription:
    last = datetime.now(timezone.utc) - timedelta(days=5 if not churned else 90)
    txns = _monthly_sub(merchant, amount, n=4)
    det  = detect_for_merchant(txns)
    if det is None:
        # Fallback: build manually
        from services.subscription_engine.predictor import detect_churn, predict_next_billing
        churn = detect_churn(last, cycle, 30)
        next_d = predict_next_billing(last, cycle, 30)
        det = DetectedSubscription(
            merchant=merchant, display_name=merchant,
            normalised_key=merchant.lower(),
            cycle=cycle, avg_amount=amount, min_amount=amount, max_amount=amount,
            monthly_equivalent=amount, currency="INR",
            occurrence_count=4, confidence=0.85,
            periodicity_score=0.90, amount_consistency=1.0,
            gap_stats={"mean": 30, "std": 0.5, "cv": 0.01, "n": 3},
            first_seen=last - timedelta(days=90),
            last_charged=last, next_billing_date=next_d,
            days_until_charge=(next_d - datetime.now(timezone.utc)).days,
            churn=churn, transaction_ids=[],
            category="Entertainment", logo_emoji="🎬",
            website_url="https://netflix.com", is_known_service=True,
        )
    return det


class TestAnalysePortfolio:
    def test_returns_portfolio(self):
        detected = [_make_detected("Netflix", 649)]
        p = analyse_portfolio(detected, monthly_income=85000)
        assert p is not None

    def test_total_monthly_cost_correct(self):
        detected = [
            _make_detected("Netflix", 649),
            _make_detected("Spotify", 119),
        ]
        p = analyse_portfolio(detected, monthly_income=85000)
        assert p.total_monthly_cost >= 649 + 119

    def test_burden_levels(self):
        # Low burden
        subs_low  = [_make_detected("Netflix", 649)]
        p_low = analyse_portfolio(subs_low, monthly_income=85000)
        assert p_low.income_burden_level in ("low", "moderate")

        # High burden
        subs_high = [_make_detected("Service", 50000)]
        p_high = analyse_portfolio(subs_high, monthly_income=85000)
        assert p_high.income_burden_level in ("high", "critical")

    def test_category_breakdown_present(self):
        p = analyse_portfolio([_make_detected()], monthly_income=85000)
        assert len(p.category_breakdown) > 0

    def test_charts_present(self):
        p = analyse_portfolio([_make_detected()], monthly_income=85000)
        assert "category_pie"     in p.charts
        assert "monthly_cost_bar" in p.charts

    def test_empty_subscriptions(self):
        p = analyse_portfolio([], monthly_income=85000)
        assert p.total_monthly_cost == 0
        assert p.active_count       == 0


# ════════════════════════════════════════════════════════════════════════════
# API routes
# ════════════════════════════════════════════════════════════════════════════

TXN_BASE = {
    "date": "2024-01-15T10:00:00",
    "description": "Netflix Monthly",
    "merchant": "Netflix",
    "amount": 649.0,
    "transaction_type": "debit",
    "category": "Entertainment",
}


async def _seed_recurring(client, merchant: str, amount: float, count: int):
    """Insert n transactions spaced 30 days apart."""
    for i in range(count):
        days = (count - i) * 30
        charge_date = (
            __import__("datetime").datetime.now() -
            __import__("datetime").timedelta(days=days)
        ).strftime("%Y-%m-%dT%H:%M:%S")
        await client.post("/api/transactions/", json={
            **TXN_BASE,
            "date":        charge_date,
            "merchant":    merchant,
            "amount":      float(amount),
            "description": f"{merchant} Monthly",
        })


@pytest.mark.asyncio
async def test_detect_endpoint_structure(auth_client):
    client, _ = auth_client
    await _seed_recurring(client, "Netflix", 649, 4)
    resp = await client.get("/api/subscriptions/detect")
    assert resp.status_code == 200
    body = resp.json()
    assert "detected"      in body
    assert "total"         in body
    assert "total_monthly" in body


@pytest.mark.asyncio
async def test_detect_returns_netflix(auth_client):
    client, _ = auth_client
    await _seed_recurring(client, "Netflix", 649, 4)
    resp      = await client.get("/api/subscriptions/detect")
    merchants = [d["merchant"] for d in resp.json()["detected"]]
    assert any("Netflix" in m or "netflix" in m.lower() for m in merchants)


@pytest.mark.asyncio
async def test_detect_has_confidence(auth_client):
    client, _ = auth_client
    await _seed_recurring(client, "Spotify", 119, 4)
    resp = await client.get("/api/subscriptions/detect")
    for det in resp.json()["detected"]:
        assert 0.0 <= det["confidence"] <= 1.0


@pytest.mark.asyncio
async def test_detect_has_gap_stats(auth_client):
    client, _ = auth_client
    await _seed_recurring(client, "Netflix", 649, 4)
    resp = await client.get("/api/subscriptions/detect")
    for det in resp.json()["detected"]:
        assert "gap_stats" in det
        assert "mean" in det["gap_stats"]


@pytest.mark.asyncio
async def test_portfolio_structure(auth_client):
    client, _ = auth_client
    await _seed_recurring(client, "Netflix", 649, 4)
    resp = await client.get("/api/subscriptions/portfolio")
    assert resp.status_code == 200
    body = resp.json()
    for key in ["total_monthly_cost", "pct_of_income", "income_burden_level",
                "category_breakdown", "charts", "alerts", "optimisation_tips"]:
        assert key in body


@pytest.mark.asyncio
async def test_upcoming_endpoint(auth_client):
    client, _ = auth_client
    await _seed_recurring(client, "Netflix", 649, 4)
    resp = await client.get("/api/subscriptions/upcoming?days=60")
    assert resp.status_code == 200
    body = resp.json()
    assert "upcoming"    in body
    assert "window_days" in body
    assert body["window_days"] == 60


@pytest.mark.asyncio
async def test_alerts_endpoint(auth_client):
    client, _ = auth_client
    await _seed_recurring(client, "Netflix", 649, 4)
    resp = await client.get("/api/subscriptions/alerts")
    assert resp.status_code == 200
    body = resp.json()
    assert "alerts" in body
    assert "total"  in body


@pytest.mark.asyncio
async def test_churned_endpoint(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/subscriptions/churned")
    assert resp.status_code == 200
    assert "churned" in resp.json()


@pytest.mark.asyncio
async def test_sync_creates_subscriptions(auth_client):
    client, _ = auth_client
    await _seed_recurring(client, "Netflix", 649, 4)
    resp = await client.post("/api/subscriptions/sync")
    assert resp.status_code == 200
    body = resp.json()
    assert "created"   in body
    assert "updated"   in body
    assert "unchanged" in body


@pytest.mark.asyncio
async def test_sync_then_list(auth_client):
    client, _ = auth_client
    await _seed_recurring(client, "Netflix", 649, 4)
    await client.post("/api/subscriptions/sync")
    list_resp = await client.get("/api/subscriptions/")
    assert list_resp.status_code == 200
    assert isinstance(list_resp.json(), list)


@pytest.mark.asyncio
async def test_sync_idempotent(auth_client):
    client, _ = auth_client
    await _seed_recurring(client, "Netflix", 649, 4)
    resp1 = await client.post("/api/subscriptions/sync")
    resp2 = await client.post("/api/subscriptions/sync")
    assert resp1.status_code == 200
    assert resp2.status_code == 200
    # Second sync should create 0 new
    assert resp2.json()["created"] == 0


@pytest.mark.asyncio
async def test_manual_subscription_create(auth_client):
    client, _ = auth_client
    resp = await client.post("/api/subscriptions/", json={
        "merchant":      "Hotstar",
        "amount":        299.0,
        "billing_cycle": "monthly",
        "category":      "Entertainment",
    })
    assert resp.status_code == 201
    body = resp.json()
    assert body["merchant"]          == "Hotstar"
    assert body["monthly_equivalent"] == 299.0
    assert body["is_confirmed"]       is True


@pytest.mark.asyncio
async def test_cancel_subscription(auth_client):
    client, _ = auth_client
    create = await client.post("/api/subscriptions/", json={
        "merchant": "TestSub", "amount": 100.0, "billing_cycle": "monthly"
    })
    sub_id = create.json()["id"]
    cancel = await client.post(f"/api/subscriptions/{sub_id}/cancel")
    assert cancel.status_code == 200
    assert cancel.json()["is_cancelled"] is True


@pytest.mark.asyncio
async def test_confirm_subscription(auth_client):
    client, _ = auth_client
    # Auto-detect and sync
    await _seed_recurring(client, "Netflix", 649, 4)
    await client.post("/api/subscriptions/sync")
    subs = (await client.get("/api/subscriptions/")).json()
    if subs:
        sub_id  = subs[0]["id"]
        confirm = await client.post(f"/api/subscriptions/{sub_id}/confirm")
        assert confirm.status_code == 200
        assert confirm.json()["is_confirmed"] is True


@pytest.mark.asyncio
async def test_detect_min_confidence_filter(auth_client):
    client, _ = auth_client
    await _seed_recurring(client, "Netflix", 649, 4)
    resp_strict = await client.get("/api/subscriptions/detect?min_confidence=0.99")
    resp_loose  = await client.get("/api/subscriptions/detect?min_confidence=0.10")
    assert resp_loose.json()["total"] >= resp_strict.json()["total"]


@pytest.mark.asyncio
async def test_subscription_requires_auth(client):
    resp = await client.get("/api/subscriptions/detect")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_portfolio_charts_have_data(auth_client):
    client, _ = auth_client
    await _seed_recurring(client, "Netflix", 649, 4)
    resp   = await client.get("/api/subscriptions/portfolio")
    charts = resp.json()["charts"]
    assert "category_pie"     in charts
    assert "monthly_cost_bar" in charts
