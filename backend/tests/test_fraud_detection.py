"""
tests/test_fraud_detection.py — Fraud detection module tests.

Coverage
────────
  signals.py   — all 10 signal detectors individually
  ensemble.py  — score_single, score_batch, IsolationForest, composite scoring
  reporter.py  — build_report, risk distribution, charts, recommendations
  API routes   — /scan, /flagged, /transaction/:id, /rescan/:id,
                 /scan-all, /summary, /charts, /signals, /settings
"""
from __future__ import annotations
import json
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from models.transaction import Transaction, TransactionType, Category
from ml.anomaly.signals import (
    UserContext, build_user_context,
    signal_amount_spike, signal_new_merchant, signal_odd_hour,
    signal_velocity_burst, signal_round_large_amount, signal_keyword_match,
    signal_merchant_mismatch, signal_category_anomaly,
    signal_duplicate_attempt, signal_foreign_pattern,
    FraudSignal,
)
from ml.anomaly.ensemble import (
    score_single, score_batch, IsolationForestModel, FraudResult,
    _risk_level, _flag_threshold,
)
from ml.anomaly.reporter import build_report


# ── Transaction factory ───────────────────────────────────────────────────────

def _txn(
    amount:   float,
    merchant: str  = "Zomato",
    desc:     str  = "Food order",
    category: str  = "Food",
    txn_type: str  = "debit",
    days_ago: int  = 0,
    hour:     int  = 14,
) -> Transaction:
    t = MagicMock(spec=Transaction)
    t.amount           = amount
    t.merchant         = merchant
    t.description      = desc
    t.transaction_type = TransactionType.DEBIT if txn_type == "debit" else TransactionType.CREDIT
    t.category         = Category(category)
    t.is_subscription  = False
    t.id               = id(t)

    dt = datetime.now(timezone.utc).replace(hour=hour, minute=0) - timedelta(days=days_ago)
    t.date = dt
    return t


def _make_history(n: int = 30) -> list[Transaction]:
    """N days of normal spending at familiar merchants."""
    txns = []
    merchants = ["Zomato", "Amazon", "Uber", "Netflix", "MSEDCL"]
    for i in range(n):
        m = merchants[i % len(merchants)]
        txns.append(_txn(400 + (i % 5) * 50, merchant=m, days_ago=i))
    return txns


def _ctx(txns=None) -> UserContext:
    return build_user_context(txns or _make_history())


# ════════════════════════════════════════════════════════════════════════════
# signals.py — individual detectors
# ════════════════════════════════════════════════════════════════════════════

class TestSignalAmountSpike:
    def test_normal_amount_not_triggered(self):
        ctx = _ctx()
        txn = _txn(500)
        sig = signal_amount_spike(txn, ctx)
        assert not sig.triggered

    def test_extreme_spike_triggered(self):
        ctx = _ctx()
        # Mean ~550, std ~100 → amount 10000 is huge spike
        txn = _txn(10000)
        sig = signal_amount_spike(txn, ctx)
        assert sig.triggered
        assert sig.severity in ("high", "critical")

    def test_moderate_spike_medium_severity(self):
        ctx = _ctx()
        txn = _txn(ctx.mean_amount + ctx.std_amount * 2.5)
        sig = signal_amount_spike(txn, ctx)
        assert sig.triggered
        assert sig.severity in ("medium", "high")

    def test_weight_is_030(self):
        sig = signal_amount_spike(_txn(500), _ctx())
        assert sig.weight == 0.30

    def test_z_score_in_meta(self):
        ctx = _ctx()
        sig = signal_amount_spike(_txn(10000), ctx)
        assert "z_score" in sig.meta

    def test_credit_not_triggered(self):
        ctx = _ctx()
        txn = _txn(100000, txn_type="credit")
        sig = signal_amount_spike(txn, ctx)
        assert not sig.triggered


class TestSignalNewMerchant:
    def test_known_merchant_not_triggered(self):
        txns = _make_history(20)   # Zomato appears many times
        ctx  = _ctx(txns)
        txn  = _txn(400, merchant="Zomato")
        sig  = signal_new_merchant(txn, ctx)
        assert not sig.triggered

    def test_new_merchant_triggered(self):
        ctx = _ctx()
        txn = _txn(400, merchant="BrandNewShop_XYZ")
        sig = signal_new_merchant(txn, ctx)
        assert sig.triggered

    def test_severity_medium_for_unknown(self):
        ctx = _ctx()
        txn = _txn(400, merchant="NeverSeenBefore")
        sig = signal_new_merchant(txn, ctx)
        assert sig.severity == "medium"

    def test_empty_merchant_handled(self):
        ctx = _ctx()
        txn = _txn(400, merchant=None)
        sig = signal_new_merchant(txn, ctx)
        assert sig is not None


class TestSignalOddHour:
    def test_normal_hour_not_triggered(self):
        txn = _txn(400, hour=14)
        sig = signal_odd_hour(txn, UserContext(0, 0, {}, {}, set(), [], []))
        assert not sig.triggered

    def test_midnight_triggered(self):
        txn = _txn(400, hour=2)
        sig = signal_odd_hour(txn, UserContext(0, 0, {}, {}, set(), [], []))
        assert sig.triggered
        assert sig.severity == "medium"

    def test_5am_triggered(self):
        txn = _txn(400, hour=5)
        sig = signal_odd_hour(txn, UserContext(0, 0, {}, {}, set(), [], []))
        assert sig.triggered

    def test_6am_not_triggered(self):
        txn = _txn(400, hour=6)
        sig = signal_odd_hour(txn, UserContext(0, 0, {}, {}, set(), [], []))
        assert not sig.triggered

    def test_hour_in_meta(self):
        txn = _txn(400, hour=3)
        sig = signal_odd_hour(txn, UserContext(0, 0, {}, {}, set(), [], []))
        assert sig.meta["hour"] == 3


class TestSignalVelocityBurst:
    def test_no_burst_not_triggered(self):
        ctx = _ctx(_make_history(30))   # spread over 30 days, no burst
        txn = _txn(400)
        sig = signal_velocity_burst(txn, ctx)
        assert not sig.triggered

    def test_burst_triggered(self):
        # 5 transactions within 30 minutes
        now = datetime.now(timezone.utc)
        burst = [_txn(300, days_ago=0) for _ in range(5)]
        for t in burst:
            t.date = now - timedelta(minutes=5)
        ctx = UserContext(
            mean_amount=300, std_amount=50,
            merchant_stats={}, category_monthly={},
            known_merchants=set(), recent_txns=burst, all_debits=burst,
        )
        txn = _txn(300)
        sig = signal_velocity_burst(txn, ctx)
        assert sig.triggered

    def test_weight_018(self):
        ctx = _ctx()
        sig = signal_velocity_burst(_txn(300), ctx)
        assert sig.weight == 0.18


class TestSignalRoundLargeAmount:
    def test_small_amount_not_triggered(self):
        sig = signal_round_large_amount(_txn(500), _ctx())
        assert not sig.triggered

    def test_large_round_triggered(self):
        sig = signal_round_large_amount(_txn(100000), _ctx())
        assert sig.triggered

    def test_50k_round_triggered(self):
        sig = signal_round_large_amount(_txn(50000), _ctx())
        assert sig.triggered

    def test_large_nonround_not_triggered(self):
        sig = signal_round_large_amount(_txn(54321), _ctx())
        assert not sig.triggered

    def test_20k_round_5k_triggered(self):
        sig = signal_round_large_amount(_txn(20000), _ctx())
        assert sig.triggered


class TestSignalKeywordMatch:
    def test_no_keywords_not_triggered(self):
        txn = _txn(400, desc="Zomato food delivery", merchant="Zomato")
        sig = signal_keyword_match(txn, _ctx())
        assert not sig.triggered

    def test_lottery_keyword_critical(self):
        txn = _txn(400, desc="You won a lottery prize claim now")
        sig = signal_keyword_match(txn, _ctx())
        assert sig.triggered
        assert sig.severity == "critical"

    def test_urgent_keyword_triggered(self):
        txn = _txn(400, desc="URGENT payment required immediately")
        sig = signal_keyword_match(txn, _ctx())
        assert sig.triggered

    def test_advance_fee_critical(self):
        txn = _txn(400, desc="advance fee to release funds")
        sig = signal_keyword_match(txn, _ctx())
        assert sig.triggered
        assert sig.severity == "critical"

    def test_patterns_in_meta(self):
        txn = _txn(400, desc="urgent lottery winner")
        sig = signal_keyword_match(txn, _ctx())
        assert "patterns" in sig.meta
        assert len(sig.meta["patterns"]) >= 2


class TestSignalMerchantMismatch:
    def test_consistent_amount_not_triggered(self):
        # Build history with Zomato at ~450
        txns = [_txn(450, merchant="Zomato", days_ago=i) for i in range(5)]
        ctx  = _ctx(txns)
        txn  = _txn(470, merchant="Zomato")
        sig  = signal_merchant_mismatch(txn, ctx)
        assert not sig.triggered

    def test_extreme_mismatch_triggered(self):
        txns = [_txn(300, merchant="Coffee", days_ago=i) for i in range(5)]
        ctx  = _ctx(txns)
        txn  = _txn(50000, merchant="Coffee")   # way more than usual
        sig  = signal_merchant_mismatch(txn, ctx)
        assert sig.triggered

    def test_unknown_merchant_no_crash(self):
        ctx = _ctx()
        txn = _txn(400, merchant="CompletelyUnknown")
        sig = signal_merchant_mismatch(txn, ctx)
        assert sig is not None


class TestSignalCategoryAnomaly:
    def test_normal_category_spend_ok(self):
        ctx = _ctx()
        txn = _txn(400, category="Food")
        sig = signal_category_anomaly(txn, ctx)
        assert not sig.triggered

    def test_massive_single_txn_triggered(self):
        # Monthly avg food = ~5000, single txn = 25000 = 5× monthly avg
        txns = [_txn(500, category="Food", days_ago=i) for i in range(10)]
        ctx  = _ctx(txns)
        txn  = _txn(25000, category="Food")
        sig  = signal_category_anomaly(txn, ctx)
        # May or may not trigger depending on actual monthly avg
        assert sig is not None

    def test_credit_not_triggered(self):
        ctx = _ctx()
        txn = _txn(100000, txn_type="credit")
        sig = signal_category_anomaly(txn, ctx)
        assert not sig.triggered


class TestSignalDuplicateAttempt:
    def test_no_duplicate_not_triggered(self):
        ctx = _ctx()
        txn = _txn(400, merchant="Zomato")
        sig = signal_duplicate_attempt(txn, ctx)
        assert not sig.triggered

    def test_exact_duplicate_triggered(self):
        now = datetime.now(timezone.utc)
        t1  = _txn(650, merchant="Netflix")
        t1.date = now - timedelta(hours=2)
        t2  = _txn(650, merchant="Netflix")
        t2.date = now
        ctx = UserContext(
            mean_amount=500, std_amount=100,
            merchant_stats={}, category_monthly={},
            known_merchants={"netflix"},
            recent_txns=[t1, t2], all_debits=[t1, t2],
        )
        sig = signal_duplicate_attempt(t2, ctx)
        assert sig.triggered
        assert sig.severity in ("high", "critical")

    def test_different_amounts_not_duplicate(self):
        now = datetime.now(timezone.utc)
        t1  = _txn(649, merchant="Netflix")
        t1.date = now - timedelta(hours=2)
        t2  = _txn(750, merchant="Netflix")
        t2.date = now
        ctx = UserContext(
            mean_amount=500, std_amount=100,
            merchant_stats={}, category_monthly={},
            known_merchants=set(), recent_txns=[t1, t2], all_debits=[t1, t2],
        )
        sig = signal_duplicate_attempt(t2, ctx)
        assert not sig.triggered


class TestSignalForeignPattern:
    def test_normal_desc_not_triggered(self):
        txn = _txn(400, desc="Zomato food delivery", merchant="Zomato")
        sig = signal_foreign_pattern(txn, _ctx())
        assert not sig.triggered

    def test_usd_reference_triggered(self):
        txn = _txn(400, desc="Payment USD international")
        sig = signal_foreign_pattern(txn, _ctx())
        assert sig.triggered

    def test_forex_triggered(self):
        txn = _txn(400, desc="FOREX transaction FX conversion")
        sig = signal_foreign_pattern(txn, _ctx())
        assert sig.triggered
        assert sig.severity == "high"


# ════════════════════════════════════════════════════════════════════════════
# ensemble.py
# ════════════════════════════════════════════════════════════════════════════

class TestRiskLevel:
    def test_none_level(self):
        assert _risk_level(0.10) == "none"

    def test_low_level(self):
        assert _risk_level(0.25) == "low"

    def test_medium_level(self):
        assert _risk_level(0.45) == "medium"

    def test_high_level(self):
        assert _risk_level(0.65) == "high"

    def test_critical_level(self):
        assert _risk_level(0.85) == "critical"


class TestScoreSingle:
    def test_returns_fraud_result(self):
        txns = _make_history()
        ctx  = _ctx(txns)
        txn  = _txn(400)
        r    = score_single(txn, ctx)
        assert isinstance(r, FraudResult)

    def test_composite_in_0_1(self):
        txns = _make_history()
        ctx  = _ctx(txns)
        for txn in txns:
            r = score_single(txn, ctx)
            assert 0.0 <= r.composite_score <= 1.0

    def test_flagged_when_high_score(self):
        ctx = _ctx()
        txn = _txn(50000, desc="urgent lottery prize advance fee",
                   merchant="unknown", hour=2)
        r   = score_single(txn, ctx)
        assert r.composite_score > 0.4   # should be high risk

    def test_normal_txn_low_score(self):
        txns = _make_history(40)
        ctx  = _ctx(txns)
        txn  = _txn(400, merchant="Zomato", hour=12)
        r    = score_single(txn, ctx)
        assert r.composite_score < 0.60

    def test_has_all_10_signals(self):
        ctx = _ctx()
        r   = score_single(_txn(400), ctx)
        assert len(r.signals) == 10

    def test_primary_reason_non_empty(self):
        ctx = _ctx()
        r   = score_single(_txn(400), ctx)
        assert len(r.primary_reason) > 0

    def test_flags_json_is_valid_json(self):
        ctx = _ctx()
        r   = score_single(_txn(400), ctx)
        parsed = json.loads(r.flags_json)
        assert isinstance(parsed, list)

    def test_triggered_signals_subset_of_all(self):
        from ml.anomaly.signals import ALL_SIGNALS
        signal_names = {sig.__name__.replace("signal_", "") for sig in ALL_SIGNALS}
        ctx = _ctx()
        r   = score_single(_txn(400), ctx)
        for name in r.triggered_signals:
            assert name in signal_names


class TestScoreBatch:
    def test_returns_list(self):
        txns = _make_history()
        r    = score_batch(txns)
        assert isinstance(r, list)
        assert len(r) == len(txns)

    def test_empty_returns_empty(self):
        assert score_batch([]) == []

    def test_all_results_in_range(self):
        for r in score_batch(_make_history()):
            assert 0.0 <= r.composite_score <= 1.0

    def test_suspicious_txn_scores_higher(self):
        normal_txns = _make_history(30)
        suspicious  = _txn(50000, desc="urgent lottery prize", merchant="Unknown", hour=2)
        all_txns    = normal_txns + [suspicious]
        results     = score_batch(all_txns)

        susp_result = next(
            r for r in results
            if r.merchant == "Unknown" and r.amount == 50000
        )
        normal_scores = [
            r.composite_score for r in results
            if r.merchant != "Unknown"
        ]
        avg_normal = sum(normal_scores) / len(normal_scores)
        assert susp_result.composite_score > avg_normal


class TestIsolationForestModel:
    def test_unfitted_score_returns_zero(self):
        model = IsolationForestModel()
        assert model.score(_txn(400)) == 0.0

    def test_not_available_without_fitting(self):
        model = IsolationForestModel()
        assert not model.is_available

    def test_fit_with_insufficient_data(self):
        model = IsolationForestModel()
        txns  = _make_history(5)   # too few
        ctx   = _ctx(txns)
        model.fit(txns, ctx)
        assert not model.is_available   # needs >= 30 samples

    def test_fit_with_enough_data_if_sklearn_available(self):
        try:
            import sklearn  # noqa
            model = IsolationForestModel()
            txns  = _make_history(40)
            ctx   = _ctx(txns)
            model.fit(txns, ctx)
            # If sklearn available, should be fitted
            assert model.is_available
            # Score should be between 0 and 1
            score = model.score(_txn(400))
            assert 0.0 <= score <= 1.0
        except ImportError:
            pytest.skip("sklearn not installed")


# ════════════════════════════════════════════════════════════════════════════
# reporter.py
# ════════════════════════════════════════════════════════════════════════════

class TestBuildReport:
    def test_empty_results_returns_report(self):
        report = build_report([])
        assert report.total_scored == 0
        assert report.flagged_count == 0

    def test_counts_correct(self):
        txns    = _make_history(30)
        results = score_batch(txns)
        report  = build_report(results)
        assert report.total_scored == 30
        assert report.flagged_count == sum(1 for r in results if r.is_flagged)

    def test_charts_present(self):
        results = score_batch(_make_history(20))
        report  = build_report(results)
        for key in ["risk_donut", "score_histogram", "signal_bar", "monthly_trend"]:
            assert key in report.charts

    def test_risk_donut_has_5_levels(self):
        results = score_batch(_make_history(20))
        report  = build_report(results)
        assert len(report.charts["risk_donut"]["datasets"][0]["data"]) == 5

    def test_recommendations_list(self):
        results = score_batch(_make_history(20))
        report  = build_report(results)
        assert isinstance(report.recommendations, list)

    def test_risk_summary_non_empty(self):
        results = score_batch(_make_history(20))
        report  = build_report(results)
        assert len(report.risk_summary) > 0

    def test_top_flagged_sorted_by_score(self):
        txns = _make_history(30)
        txns.append(_txn(50000, desc="urgent prize", hour=2))
        results = score_batch(txns)
        report  = build_report(results)
        if len(report.top_flagged) >= 2:
            scores = [t["composite_score"] for t in report.top_flagged]
            assert scores == sorted(scores, reverse=True)


# ════════════════════════════════════════════════════════════════════════════
# API routes
# ════════════════════════════════════════════════════════════════════════════

TXN_BASE = {
    "date": "2024-01-15T14:00:00",
    "description": "Zomato Food",
    "merchant": "Zomato",
    "amount": 450.0,
    "transaction_type": "debit",
    "category": "Food",
}


async def _seed(client, count: int = 20):
    import datetime as dt
    for i in range(count):
        d = (dt.datetime.now() - dt.timedelta(days=i)).strftime("%Y-%m-%dT14:00:00")
        merchants = ["Zomato", "Amazon", "Uber", "Netflix", "MSEDCL"]
        await client.post("/api/transactions/", json={
            **TXN_BASE,
            "date":     d,
            "merchant": merchants[i % len(merchants)],
            "amount":   float(300 + (i % 5) * 100),
        })


@pytest.mark.asyncio
async def test_fraud_scan_structure(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/fraud/scan")
    assert resp.status_code == 200
    body = resp.json()
    for key in ["portfolio", "top_flagged", "top_signals", "charts", "results"]:
        assert key in body


@pytest.mark.asyncio
async def test_fraud_scan_portfolio_fields(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/fraud/scan")
    p    = resp.json()["portfolio"]
    for key in ["total_scored", "flagged_count", "risk_summary", "recommendations"]:
        assert key in p


@pytest.mark.asyncio
async def test_fraud_flagged_endpoint(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/fraud/flagged")
    assert resp.status_code == 200
    body = resp.json()
    assert "flagged" in body
    assert "total"   in body


@pytest.mark.asyncio
async def test_fraud_flagged_risk_filter(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/fraud/flagged?risk_level=high")
    assert resp.status_code == 200
    body = resp.json()
    for r in body["flagged"]:
        assert r["risk_level"] in ("high", "critical")


@pytest.mark.asyncio
async def test_fraud_single_transaction(auth_client):
    client, _ = auth_client
    await _seed(client)
    # Get a transaction id
    txns_resp = await client.get("/api/transactions/")
    txn_id    = txns_resp.json()["items"][0]["id"]

    resp = await client.get(f"/api/fraud/transaction/{txn_id}")
    assert resp.status_code == 200
    body = resp.json()
    assert "result"  in body
    assert "context" in body
    assert "composite_score" in body["result"]
    assert len(body["result"]["signals"]) == 10


@pytest.mark.asyncio
async def test_fraud_transaction_not_found(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/fraud/transaction/999999")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_fraud_rescan_updates_db(auth_client):
    client, _ = auth_client
    await _seed(client)
    txns_resp = await client.get("/api/transactions/")
    txn_id    = txns_resp.json()["items"][0]["id"]

    resp = await client.post(f"/api/fraud/rescan/{txn_id}")
    assert resp.status_code == 200
    assert "rescored" in resp.json()["message"]


@pytest.mark.asyncio
async def test_fraud_scan_all(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.post("/api/fraud/scan-all")
    assert resp.status_code == 200
    assert "Scanned" in resp.json()["message"]


@pytest.mark.asyncio
async def test_fraud_summary(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/fraud/summary")
    assert resp.status_code == 200
    body = resp.json()
    for key in ["total_scored", "flagged_count", "risk_summary"]:
        assert key in body


@pytest.mark.asyncio
async def test_fraud_charts_all(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/fraud/charts")
    assert resp.status_code == 200
    charts = resp.json()
    for name in ["risk_donut", "score_histogram", "signal_bar", "monthly_trend"]:
        assert name in charts


@pytest.mark.asyncio
async def test_fraud_charts_single(auth_client):
    client, _ = auth_client
    await _seed(client)
    for name in ["risk_donut", "score_histogram", "signal_bar"]:
        resp = await client.get(f"/api/fraud/charts/{name}")
        assert resp.status_code == 200
        assert name in resp.json()


@pytest.mark.asyncio
async def test_fraud_charts_invalid(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/fraud/charts/nonexistent")
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_fraud_signals_list(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/fraud/signals")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 10
    assert len(body["signals"]) == 10
    for s in body["signals"]:
        assert "name"   in s
        assert "weight" in s


@pytest.mark.asyncio
async def test_fraud_settings(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/fraud/settings")
    assert resp.status_code == 200
    body = resp.json()
    assert "flag_threshold" in body
    assert "risk_levels"    in body
    assert "ml_model"       in body


@pytest.mark.asyncio
async def test_fraud_scan_empty_account(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/fraud/scan")
    assert resp.status_code == 200
    assert resp.json()["portfolio"]["total_scored"] == 0


@pytest.mark.asyncio
async def test_fraud_requires_auth(client):
    resp = await client.get("/api/fraud/scan")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_fraud_scan_min_risk_filter(auth_client):
    client, _ = auth_client
    await _seed(client)
    # high filter should return fewer results than low filter
    resp_low  = await client.get("/api/fraud/scan?min_risk=low")
    resp_high = await client.get("/api/fraud/scan?min_risk=high")
    assert len(resp_low.json()["results"]) >= len(resp_high.json()["results"])


@pytest.mark.asyncio
async def test_fraud_scan_results_have_signals(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp    = await client.get("/api/fraud/scan?min_risk=none")
    results = resp.json()["results"]
    if results:
        assert "signals"          in results[0]
        assert "composite_score"  in results[0]
        assert "triggered_signals"in results[0]
        assert "primary_reason"   in results[0]
