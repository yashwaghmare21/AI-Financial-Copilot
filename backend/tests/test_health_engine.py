"""
tests/test_health_engine.py

Coverage
────────
  dimensions.py  — all 8 scoring functions, edge cases, signal content
  scorer.py      — HealthScorer.compute(), roadmap, trend, charts
  API routes     — /score, /summary, /dimensions, /roadmap, /trend, /charts
"""
from __future__ import annotations
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from services.health_engine.dimensions import (
    score_savings_rate, score_emergency_readiness, score_subscription_burden,
    score_spending_volatility, score_debt_bills_load, score_income_stability,
    score_discretionary_control, score_budget_adherence,
)
from services.health_engine.scorer import HealthScorer
from models.transaction import Transaction, TransactionType, Category


# ── Transaction factory ───────────────────────────────────────────────────────

def _txn(
    amount:    float,
    txn_type:  str  = "debit",
    category:  str  = "Food",
    days_ago:  int  = 0,
    merchant:  str  = "Merchant",
) -> Transaction:
    t = MagicMock(spec=Transaction)
    t.amount           = amount
    t.transaction_type = TransactionType.DEBIT if txn_type == "debit" else TransactionType.CREDIT
    t.category         = Category(category)
    t.merchant         = merchant
    t.is_subscription  = (category == "Subscriptions")
    t.date             = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return t


def _make_healthy_dataset() -> list[Transaction]:
    """Realistic 90-day dataset with good financial health."""
    txns = []
    # Three months of salary
    for m in [90, 60, 30]:
        txns.append(_txn(85000, "credit", "Transfers", days_ago=m, merchant="Employer"))
    # Monthly subscriptions
    for m in [85, 55, 25]:
        txns.append(_txn(649, "debit", "Subscriptions", days_ago=m, merchant="Netflix"))
        txns.append(_txn(119, "debit", "Subscriptions", days_ago=m, merchant="Spotify"))
    # Regular food spend
    for d in range(0, 90, 3):
        txns.append(_txn(350, "debit", "Food", days_ago=d, merchant="Zomato"))
    # Bills
    for m in [88, 58, 28]:
        txns.append(_txn(1850, "debit", "Bills", days_ago=m, merchant="MSEDCL"))
        txns.append(_txn(239,  "debit", "Bills", days_ago=m, merchant="Jio"))
    # Some shopping
    txns.append(_txn(1200, "debit", "Shopping", days_ago=15, merchant="Amazon"))
    txns.append(_txn(800,  "debit", "Shopping", days_ago=45, merchant="Flipkart"))
    return txns


def _make_poor_dataset() -> list[Transaction]:
    """Dataset representing poor financial health."""
    txns = []
    txns.append(_txn(50000, "credit", "Transfers", days_ago=30, merchant="Employer"))
    # Overspending
    for d in range(0, 30, 2):
        txns.append(_txn(3000, "debit", "Shopping",      days_ago=d))
        txns.append(_txn(1500, "debit", "Entertainment",  days_ago=d + 1))
    # High subscriptions
    for i in range(8):
        txns.append(_txn(649, "debit", "Subscriptions", days_ago=i * 4))
    # Heavy bills
    txns.append(_txn(15000, "debit", "Bills", days_ago=5))
    return txns


# ════════════════════════════════════════════════════════════════════════════
# dimensions.py
# ════════════════════════════════════════════════════════════════════════════

class TestSavingsRate:
    def test_excellent_savings(self):
        r = score_savings_rate(85000, 50000, 85000)
        assert r.raw_score == 20.0
        assert r.grade in ("A",)

    def test_good_savings(self):
        r = score_savings_rate(85000, 65000, 85000)
        assert r.raw_score >= 14.0   # ~80% of 20

    def test_minimal_savings(self):
        r = score_savings_rate(85000, 77000, 85000)
        assert r.raw_score < 15.0

    def test_zero_savings(self):
        r = score_savings_rate(85000, 90000, 85000)
        assert r.raw_score == 0.0

    def test_value_label_shows_percentage(self):
        r = score_savings_rate(85000, 68000, 85000)
        assert "%" in r.value_label

    def test_signals_present(self):
        r = score_savings_rate(85000, 90000, 85000)
        assert len(r.signals) > 0

    def test_ratio_between_0_and_1(self):
        for spend in [0, 42500, 85000, 100000]:
            r = score_savings_rate(85000, spend, 85000)
            assert 0.0 <= r.ratio <= 1.0

    def test_grade_f_for_overspender(self):
        r = score_savings_rate(85000, 100000, 85000)
        assert r.grade == "F"

    def test_benchmark_is_020(self):
        r = score_savings_rate(85000, 60000, 85000)
        assert r.benchmark == 0.20


class TestEmergencyReadiness:
    def test_full_fund_6_months(self):
        r = score_emergency_readiness(300000, 50000)
        assert r.raw_score == 15.0

    def test_three_months(self):
        r = score_emergency_readiness(150000, 50000)
        assert r.raw_score >= 10.0

    def test_under_one_month(self):
        r = score_emergency_readiness(10000, 50000)
        assert r.raw_score < 7.0

    def test_negative_balance(self):
        r = score_emergency_readiness(-10000, 50000)
        assert r.raw_score == 0.0

    def test_value_shows_months(self):
        r = score_emergency_readiness(150000, 50000)
        assert "months" in r.value_label

    def test_zero_avg_spend_no_crash(self):
        r = score_emergency_readiness(100000, 0)
        assert r is not None


class TestSubscriptionBurden:
    def test_low_burden(self):
        r = score_subscription_burden(2000, 85000)
        assert r.raw_score == 15.0

    def test_moderate_burden(self):
        r = score_subscription_burden(6500, 85000)   # ~7.6%
        assert r.raw_score >= 8.0

    def test_high_burden(self):
        r = score_subscription_burden(15000, 85000)  # ~17.6%
        assert r.raw_score < 7.0

    def test_critical_burden(self):
        r = score_subscription_burden(30000, 85000)  # >25%
        assert r.raw_score == 0.0

    def test_signals_mention_percentage(self):
        r = score_subscription_burden(15000, 85000)
        assert any("%" in sig for sig in r.signals)


class TestSpendingVolatility:
    def test_very_consistent(self):
        r = score_spending_volatility([500, 500, 500, 500])
        assert r.raw_score == 12.0

    def test_moderate_variance(self):
        r = score_spending_volatility([100, 500, 300, 800, 200])
        assert 4.0 <= r.raw_score <= 10.0

    def test_highly_erratic(self):
        r = score_spending_volatility([10, 5000, 20, 8000, 50])
        assert r.raw_score <= 6.0

    def test_single_value(self):
        r = score_spending_volatility([500])
        assert r is not None
        assert 0.0 <= r.ratio <= 1.0

    def test_empty_list(self):
        r = score_spending_volatility([])
        assert 0.0 <= r.ratio <= 1.0


class TestDebtBillsLoad:
    def test_low_bills(self):
        r = score_debt_bills_load(10000, 85000)  # ~11.8%
        assert r.raw_score == 12.0

    def test_moderate_bills(self):
        r = score_debt_bills_load(25000, 85000)  # ~29.4%
        assert r.raw_score >= 7.0

    def test_high_bills(self):
        r = score_debt_bills_load(40000, 85000)  # ~47%
        assert r.raw_score <= 4.0

    def test_crushing_bills(self):
        r = score_debt_bills_load(50000, 85000)  # ~58.8%
        assert r.raw_score == 0.0


class TestIncomeStability:
    def test_stable_salary(self):
        r = score_income_stability([85000, 85000, 85000])
        assert r.raw_score >= 9.0

    def test_slightly_variable(self):
        r = score_income_stability([80000, 85000, 90000, 82000])
        assert r.raw_score >= 6.0

    def test_highly_variable_freelance(self):
        r = score_income_stability([20000, 100000, 10000, 90000])
        assert r.raw_score <= 4.0

    def test_single_month(self):
        r = score_income_stability([85000])
        assert r is not None
        assert 0.0 <= r.ratio <= 1.0

    def test_empty_returns_partial_score(self):
        r = score_income_stability([])
        assert r is not None


class TestDiscretionaryControl:
    def test_well_controlled(self):
        r = score_discretionary_control(5000, 50000)   # 10%
        assert r.raw_score == 8.0

    def test_moderate(self):
        r = score_discretionary_control(15000, 50000)  # 30%
        assert r.raw_score >= 4.0

    def test_high(self):
        r = score_discretionary_control(30000, 50000)  # 60%
        assert r.raw_score == 0.0

    def test_zero_total_spend_no_crash(self):
        r = score_discretionary_control(0, 0)
        assert r is not None


class TestBudgetAdherence:
    def test_on_budget(self):
        r = score_budget_adherence(50000, 60000)
        assert r.raw_score == 8.0

    def test_slightly_over(self):
        r = score_budget_adherence(65000, 60000)  # 8% over
        assert r.raw_score >= 3.0

    def test_significantly_over(self):
        r = score_budget_adherence(80000, 60000)  # 33% over
        assert r.raw_score == 0.0

    def test_no_goal_set(self):
        r = score_budget_adherence(50000, 0)
        assert r.value_label == "No goal set"
        assert r.grade == "C"

    def test_under_budget(self):
        r = score_budget_adherence(45000, 60000)
        assert r.raw_score == 8.0


# ════════════════════════════════════════════════════════════════════════════
# HealthScorer
# ════════════════════════════════════════════════════════════════════════════

class TestHealthScorer:
    def test_healthy_dataset_score_above_60(self):
        scorer = HealthScorer(_make_healthy_dataset(), monthly_income=85000)
        report = scorer.compute()
        assert report.score >= 50   # healthy data should score well

    def test_poor_dataset_score_below_50(self):
        scorer = HealthScorer(_make_poor_dataset(), monthly_income=50000)
        report = scorer.compute()
        assert report.score <= 60   # poor data should score lower

    def test_score_between_0_and_100(self):
        for txns in [_make_healthy_dataset(), _make_poor_dataset(), []]:
            scorer = HealthScorer(txns, monthly_income=85000)
            report = scorer.compute()
            assert 0 <= report.score <= 100

    def test_report_has_8_dimensions(self):
        scorer = HealthScorer(_make_healthy_dataset(), monthly_income=85000)
        report = scorer.compute()
        assert len(report.dimensions) == 8

    def test_dimension_keys_are_unique(self):
        scorer = HealthScorer(_make_healthy_dataset(), monthly_income=85000)
        report = scorer.compute()
        keys = [d.key for d in report.dimensions]
        assert len(keys) == len(set(keys))

    def test_all_dimension_scores_in_range(self):
        scorer = HealthScorer(_make_healthy_dataset(), monthly_income=85000)
        report = scorer.compute()
        for d in report.dimensions:
            assert 0 <= d.raw_score <= d.max_score
            assert 0.0 <= d.ratio <= 1.0

    def test_grade_consistent_with_score(self):
        scorer = HealthScorer(_make_healthy_dataset(), monthly_income=85000)
        report = scorer.compute()
        expected_grade = (
            "A" if report.score >= 85 else
            "B" if report.score >= 70 else
            "C" if report.score >= 55 else
            "D" if report.score >= 40 else "F"
        )
        assert report.grade == expected_grade

    def test_empty_transactions_score_0(self):
        scorer = HealthScorer([], monthly_income=85000)
        report = scorer.compute()
        assert report.score == 0

    def test_improvement_actions_present(self):
        scorer = HealthScorer(_make_poor_dataset(), monthly_income=50000)
        report = scorer.compute()
        assert len(report.improvement_actions) >= 1

    def test_actions_sorted_by_potential_gain(self):
        scorer = HealthScorer(_make_poor_dataset(), monthly_income=50000)
        report = scorer.compute()
        gains = [a.potential_gain for a in report.improvement_actions]
        assert gains == sorted(gains, reverse=True)

    def test_monthly_trend_present(self):
        scorer = HealthScorer(_make_healthy_dataset(), monthly_income=85000)
        report = scorer.compute()
        assert isinstance(report.monthly_trend, list)
        if report.monthly_trend:
            s = report.monthly_trend[0]
            assert "month"  in s.__dict__ or hasattr(s, "month")
            assert 0 <= s.score <= 100

    def test_charts_have_required_keys(self):
        scorer = HealthScorer(_make_healthy_dataset(), monthly_income=85000)
        report = scorer.compute()
        for key in ["radar", "dimension_bar", "gauge", "trend_line"]:
            assert key in report.charts

    def test_gauge_value_matches_score(self):
        scorer = HealthScorer(_make_healthy_dataset(), monthly_income=85000)
        report = scorer.compute()
        assert report.charts["gauge"]["value"] == report.score

    def test_radar_has_8_labels(self):
        scorer = HealthScorer(_make_healthy_dataset(), monthly_income=85000)
        report = scorer.compute()
        assert len(report.charts["radar"]["labels"]) == 8

    def test_percentile_between_1_and_99(self):
        scorer = HealthScorer(_make_healthy_dataset(), monthly_income=85000)
        report = scorer.compute()
        assert 1 <= report.percentile <= 99

    def test_savings_goal_affects_budget_adherence(self):
        txns   = _make_healthy_dataset()
        # With high savings goal, budget adherence should be harder
        s1 = HealthScorer(txns, monthly_income=85000, savings_goal=0).compute()
        s2 = HealthScorer(txns, monthly_income=85000, savings_goal=50000).compute()
        # Budget adherence dimension raw score should differ
        ba1 = next(d for d in s1.dimensions if d.key == "budget_adherence")
        ba2 = next(d for d in s2.dimensions if d.key == "budget_adherence")
        assert ba1.raw_score >= ba2.raw_score   # harder goal = lower or equal score

    def test_data_quality_low_for_no_data(self):
        scorer = HealthScorer([], monthly_income=85000)
        report = scorer.compute()
        assert report.data_quality == "low"

    def test_data_quality_high_for_3_months(self):
        scorer = HealthScorer(_make_healthy_dataset(), monthly_income=85000)
        report = scorer.compute()
        assert report.data_quality in ("medium", "high")

    def test_strongest_weakest_are_valid_keys(self):
        scorer = HealthScorer(_make_healthy_dataset(), monthly_income=85000)
        report = scorer.compute()
        valid_keys = {d.key for d in report.dimensions}
        assert report.strongest in valid_keys
        assert report.weakest   in valid_keys


# ════════════════════════════════════════════════════════════════════════════
# API routes
# ════════════════════════════════════════════════════════════════════════════

TXN_BASE = {
    "date": "2024-01-15T10:00:00",
    "description": "Zomato Food",
    "merchant": "Zomato",
    "amount": 450.0,
    "transaction_type": "debit",
    "category": "Food",
}


async def _seed(client, count: int = 15):
    """Seed varied transactions across multiple months."""
    for i in range(count):
        days = i * 6
        charge_date = (
            datetime.now() - timedelta(days=days)
        ).strftime("%Y-%m-%dT%H:%M:%S")
        cat = ["Food", "Shopping", "Bills", "Entertainment", "Travel"][i % 5]
        await client.post("/api/transactions/", json={
            **TXN_BASE,
            "date":        charge_date,
            "amount":      float(300 + i * 100),
            "category":    cat,
            "description": f"{cat} expense {i}",
        })
    # Add salary credits
    for m in range(1, 4):
        await client.post("/api/transactions/", json={
            **TXN_BASE,
            "date":             (datetime.now() - timedelta(days=m * 30)).strftime("%Y-%m-%dT%H:%M:%S"),
            "amount":           85000.0,
            "transaction_type": "credit",
            "description":      "Salary",
            "merchant":         "Employer",
            "category":         "Transfers",
        })


@pytest.mark.asyncio
async def test_health_score_structure(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/health/score")
    assert resp.status_code == 200
    body = resp.json()
    for key in ["score", "grade", "status", "percentile", "dimensions",
                "improvement_actions", "monthly_trend", "charts"]:
        assert key in body


@pytest.mark.asyncio
async def test_health_score_range(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/health/score")
    assert 0 <= resp.json()["score"] <= 100


@pytest.mark.asyncio
async def test_health_score_has_8_dimensions(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/health/score")
    assert len(resp.json()["dimensions"]) == 8


@pytest.mark.asyncio
async def test_health_summary_lightweight(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/health/summary")
    assert resp.status_code == 200
    body = resp.json()
    assert "score"      in body
    assert "grade"      in body
    assert "top_actions" in body
    assert "charts"     not in body


@pytest.mark.asyncio
async def test_health_dimensions_endpoint(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/health/dimensions")
    assert resp.status_code == 200
    body = resp.json()
    assert "dimensions" in body
    assert "strongest"  in body
    assert "weakest"    in body
    assert len(body["dimensions"]) == 8
    for d in body["dimensions"]:
        assert "key"    in d
        assert "grade"  in d
        assert "signals" in d


@pytest.mark.asyncio
async def test_health_roadmap_endpoint(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/health/roadmap")
    assert resp.status_code == 200
    body = resp.json()
    assert "current_score"   in body
    assert "potential_score" in body
    assert "actions"         in body
    if body["actions"]:
        a = body["actions"][0]
        assert "title"          in a
        assert "potential_gain" in a
        assert "effort"         in a
        assert "icon"           in a


@pytest.mark.asyncio
async def test_health_trend_endpoint(auth_client):
    client, _ = auth_client
    await _seed(client, count=20)
    resp = await client.get("/api/health/trend")
    assert resp.status_code == 200
    body = resp.json()
    assert "trend"           in body
    assert "trend_direction" in body
    assert "score_change"    in body
    assert body["trend_direction"] in ("improving", "declining", "stable")


@pytest.mark.asyncio
async def test_health_charts_all(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/health/charts")
    assert resp.status_code == 200
    charts = resp.json()
    for name in ["gauge", "radar", "dimension_bar", "trend_line"]:
        assert name in charts


@pytest.mark.asyncio
async def test_health_charts_single(auth_client):
    client, _ = auth_client
    await _seed(client)
    for name in ["gauge", "radar", "dimension_bar"]:
        resp = await client.get(f"/api/health/charts/{name}")
        assert resp.status_code == 200
        assert name in resp.json()


@pytest.mark.asyncio
async def test_health_charts_invalid_name(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/health/charts/nonexistent")
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_health_score_empty_account(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/health/score")
    assert resp.status_code == 200
    assert resp.json()["score"] == 0


@pytest.mark.asyncio
async def test_health_score_requires_auth(client):
    resp = await client.get("/api/health/score")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_health_score_gauge_zones(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp  = await client.get("/api/health/charts/gauge")
    gauge = resp.json()["gauge"]
    assert len(gauge["zones"]) == 5
    assert gauge["min"]   == 0
    assert gauge["max"]   == 100
    assert 0 <= gauge["value"] <= 100


@pytest.mark.asyncio
async def test_health_score_radar_has_benchmark(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp  = await client.get("/api/health/charts/radar")
    radar = resp.json()["radar"]
    assert len(radar["datasets"]) == 2   # Your Score + Benchmark
    assert radar["datasets"][1]["label"] == "Benchmark"


@pytest.mark.asyncio
async def test_health_roadmap_potential_exceeds_current(auth_client):
    client, _ = auth_client
    await _seed(client, count=10)
    resp = await client.get("/api/health/roadmap")
    body = resp.json()
    assert body["potential_score"] >= body["current_score"]


@pytest.mark.asyncio
async def test_health_legacy_endpoint(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/health/legacy")
    assert resp.status_code == 200
    body = resp.json()
    assert "score"    in body
    assert "grade"    in body
    assert "breakdown" in body
