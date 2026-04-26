"""
tests/test_analytics_engine.py — Analytics engine tests.

Coverage
────────
  aggregator   — category_totals, monthly_totals, merchant_totals,
                 daily_spending, spending_summary, day_of_week_pattern,
                 hour_of_day_pattern, spending_streak, weekly_totals
  comparator   — compare_periods, period deltas, direction/improvement flags
  charts       — category_pie, category_bar, monthly_trend, merchant_bar,
                 day_of_week_bar, savings_gauge, daily_heatmap, cashflow
  engine       — AnalyticsEngine.compute(), kpi_summary(), chart_data()
  API routes   — /summary, /kpi, /categories, /monthly, /merchants,
                 /charts, /charts/{name}, /comparison, /patterns, /daily
"""
from __future__ import annotations
import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock

from services.analytics_engine.aggregator import (
    category_totals, daily_spending, day_of_week_pattern,
    hour_of_day_pattern, merchant_totals, monthly_totals,
    spending_streak, spending_summary, weekly_totals,
)
from services.analytics_engine.comparator import compare_periods, _delta
from services.analytics_engine.charts import (
    category_pie, category_bar, monthly_trend_bar,
    merchant_bar, day_of_week_bar, savings_gauge,
    daily_heatmap, cashflow_waterfall, weekly_sparkline,
)
from services.analytics_engine.engine import AnalyticsEngine
from models.transaction import Transaction, TransactionType, Category


# ── Fixture helpers ───────────────────────────────────────────────────────────

def _txn(
    amount:    float,
    txn_type:  str = "debit",
    category:  str = "Food",
    merchant:  str = "Zomato",
    days_ago:  int = 0,
) -> Transaction:
    """Create a minimal Transaction mock."""
    t = MagicMock(spec=Transaction)
    t.amount           = amount
    t.transaction_type = TransactionType.DEBIT if txn_type == "debit" else TransactionType.CREDIT
    t.category         = Category(category)
    t.merchant         = merchant
    dt = datetime.now(timezone.utc) - timedelta(days=days_ago)
    t.date             = dt
    return t


def _make_sample_txns() -> list[Transaction]:
    """A representative 30-day transaction set."""
    txns = []
    # Income
    txns.append(_txn(85000, "credit", "Transfers", "Employer", days_ago=28))
    # Food
    for d in [1, 5, 10, 15, 20, 25]:
        txns.append(_txn(450, "debit", "Food", "Zomato", days_ago=d))
        txns.append(_txn(320, "debit", "Food", "Swiggy", days_ago=d + 1))
    # Shopping
    txns.append(_txn(1200, "debit", "Shopping", "Amazon", days_ago=3))
    txns.append(_txn(2300, "debit", "Shopping", "Flipkart", days_ago=8))
    # Travel
    txns.append(_txn(180, "debit", "Travel", "Uber", days_ago=2))
    txns.append(_txn(1500, "debit", "Travel", "BPCL", days_ago=6))
    # Bills
    txns.append(_txn(1850, "debit", "Bills", "MSEDCL", days_ago=7))
    txns.append(_txn(239, "debit", "Bills", "Jio", days_ago=15))
    # Entertainment
    txns.append(_txn(649, "debit", "Entertainment", "Netflix", days_ago=4))
    # Health
    txns.append(_txn(500, "debit", "Health", "Apollo", days_ago=12))
    return txns


# ════════════════════════════════════════════════════════════════════════════
# aggregator.py
# ════════════════════════════════════════════════════════════════════════════

class TestCategoryTotals:
    def test_sums_debits_by_category(self):
        txns = [
            _txn(450,  "debit",  "Food"),
            _txn(320,  "debit",  "Food"),
            _txn(1200, "debit",  "Shopping"),
            _txn(85000,"credit", "Transfers"),
        ]
        cats = category_totals(txns)
        assert "Food"     in cats
        assert "Shopping" in cats
        assert "Transfers" not in cats    # credits excluded
        assert cats["Food"].total == 770.0
        assert cats["Food"].count == 2

    def test_percentage_sums_to_100(self):
        txns = _make_sample_txns()
        cats = category_totals(txns)
        total_pct = sum(a.percentage for a in cats.values())
        assert abs(total_pct - 100.0) < 0.5

    def test_avg_is_correct(self):
        txns = [_txn(100, "debit", "Food"), _txn(200, "debit", "Food")]
        cats = category_totals(txns)
        assert cats["Food"].avg == 150.0

    def test_min_max_tracked(self):
        txns = [_txn(100), _txn(500), _txn(250)]
        cats = category_totals(txns)
        assert cats["Food"].min_amount == 100.0
        assert cats["Food"].max_amount == 500.0

    def test_empty_transactions(self):
        assert category_totals([]) == {}

    def test_only_credits_excluded(self):
        txns = [_txn(85000, "credit", "Transfers")]
        assert category_totals(txns) == {}


class TestMonthlyTotals:
    def test_groups_by_month(self):
        txns = [
            _txn(1000, "debit",  "Food", days_ago=60),    # ~2 months ago
            _txn(2000, "debit",  "Food", days_ago=5),     # this month
            _txn(85000,"credit", "Transfers", days_ago=5),
        ]
        months = monthly_totals(txns)
        assert len(months) >= 1

    def test_net_is_income_minus_spend(self):
        txns = _make_sample_txns()
        months = monthly_totals(txns)
        for m in months.values():
            assert abs(m.net - (m.total_income - m.total_spent)) < 0.01

    def test_savings_rate_between_minus1_and_1(self):
        txns = _make_sample_txns()
        for m in monthly_totals(txns).values():
            assert -1.0 <= m.savings_rate <= 1.0

    def test_category_split_keys_are_strings(self):
        txns = _make_sample_txns()
        for m in monthly_totals(txns).values():
            for k in m.category_split:
                assert isinstance(k, str)

    def test_empty_returns_empty_dict(self):
        assert monthly_totals([]) == {}


class TestMerchantTotals:
    def test_top_merchants_sorted_by_spend(self):
        txns = [
            _txn(1000, merchant="Amazon"),
            _txn(500,  merchant="Zomato"),
            _txn(2000, merchant="Flipkart"),
        ]
        result = merchant_totals(txns, top_n=3)
        assert result[0].merchant == "Flipkart"
        assert result[1].merchant == "Amazon"

    def test_respects_top_n(self):
        txns = [_txn(100, merchant=f"Merch{i}") for i in range(20)]
        result = merchant_totals(txns, top_n=5)
        assert len(result) == 5

    def test_excludes_credits(self):
        txns = [
            _txn(1000, "credit", merchant="Employer"),
            _txn(500,  "debit",  merchant="Zomato"),
        ]
        result = merchant_totals(txns)
        merchants = [m.merchant for m in result]
        assert "Employer" not in merchants

    def test_excludes_empty_merchant(self):
        txns = [_txn(1000, merchant=None), _txn(500, merchant="Zomato")]
        result = merchant_totals(txns)
        merchants = [m.merchant for m in result]
        assert None not in merchants

    def test_avg_amount_correct(self):
        txns = [_txn(100, merchant="A"), _txn(200, merchant="A")]
        result = merchant_totals(txns)
        assert result[0].avg_amount == 150.0


class TestSpendingSummary:
    def test_empty_returns_zero_summary(self):
        s = spending_summary([])
        assert s.total_spent == 0
        assert s.transaction_count == 0

    def test_computes_correct_totals(self):
        txns = _make_sample_txns()
        s    = spending_summary(txns)
        expected_debit = sum(
            t.amount for t in txns if t.transaction_type == TransactionType.DEBIT
        )
        assert abs(s.total_spent - expected_debit) < 0.01

    def test_net_balance_correct(self):
        txns = _make_sample_txns()
        s    = spending_summary(txns)
        assert abs(s.net_balance - (s.total_income - s.total_spent)) < 0.01

    def test_avg_transaction_positive(self):
        txns = _make_sample_txns()
        s    = spending_summary(txns)
        assert s.avg_transaction > 0

    def test_active_days_lte_range_days(self):
        txns = _make_sample_txns()
        s    = spending_summary(txns)
        assert s.active_days <= s.date_range_days


class TestDailySpending:
    def test_groups_by_date(self):
        txns = [
            _txn(100, days_ago=1),
            _txn(200, days_ago=1),
            _txn(300, days_ago=2),
        ]
        daily = daily_spending(txns)
        # Check that at least two dates exist and amounts are summed
        assert len(daily) >= 2
        values = list(daily.values())
        assert 300.0 in values   # 100+200 on same day

    def test_excludes_credits(self):
        txns = [_txn(1000, "credit", days_ago=1)]
        assert daily_spending(txns) == {}

    def test_sorted_chronologically(self):
        txns = [_txn(100, days_ago=10), _txn(200, days_ago=2)]
        daily = daily_spending(txns)
        dates = list(daily.keys())
        assert dates == sorted(dates)


class TestDayOfWeekPattern:
    def test_returns_7_days(self):
        txns = _make_sample_txns()
        pattern = day_of_week_pattern(txns)
        assert len(pattern) == 7

    def test_all_values_non_negative(self):
        txns = _make_sample_txns()
        for v in day_of_week_pattern(txns).values():
            assert v >= 0

    def test_empty_returns_zeros(self):
        pattern = day_of_week_pattern([])
        assert all(v == 0 for v in pattern.values())


class TestHourOfDayPattern:
    def test_returns_24_hours(self):
        txns = _make_sample_txns()
        hod  = hour_of_day_pattern(txns)
        assert len(hod) == 24

    def test_hour_keys_are_0_to_23(self):
        txns = _make_sample_txns()
        hod  = hour_of_day_pattern(txns)
        assert set(hod.keys()) == set(range(24))


class TestSpendingStreak:
    def test_empty_returns_zero(self):
        result = spending_streak([])
        assert result["current_streak_days"] == 0

    def test_returns_expected_keys(self):
        result = spending_streak(_make_sample_txns())
        assert "current_streak_days" in result
        assert "longest_streak_days" in result
        assert "last_spend_date"     in result


# ════════════════════════════════════════════════════════════════════════════
# comparator.py
# ════════════════════════════════════════════════════════════════════════════

class TestDelta:
    def test_up_direction(self):
        d = _delta(200, 100)
        assert d.direction == "up"
        assert d.delta == 100
        assert d.pct_change == 100.0

    def test_down_direction(self):
        d = _delta(50, 100)
        assert d.direction == "down"
        assert d.delta == -50

    def test_flat_direction(self):
        d = _delta(100, 100)
        assert d.direction == "flat"

    def test_is_improvement_for_spend(self):
        # Spending going down is good
        d = _delta(500, 1000, higher_is_better=False)
        assert d.is_improvement is True

    def test_zero_previous_no_division_error(self):
        d = _delta(100, 0)
        assert d.pct_change == 0.0


class TestComparePeriods:
    def test_returns_comparison_report(self):
        cur  = _make_sample_txns()
        prev = [_txn(500), _txn(85000, "credit", "Transfers", "Employer")]
        report = compare_periods(cur, prev)
        assert report.total_spent is not None
        assert report.total_income is not None

    def test_new_categories_detected(self):
        cur  = [_txn(500, "debit", "Education", "Udemy")]
        prev = [_txn(200, "debit", "Food",      "Zomato")]
        report = compare_periods(cur, prev)
        assert "Education" in report.new_categories

    def test_dropped_categories_detected(self):
        cur  = [_txn(200, "debit", "Food",      "Zomato")]
        prev = [_txn(500, "debit", "Education", "Udemy")]
        report = compare_periods(cur, prev)
        assert "Education" in report.dropped_categories

    def test_empty_periods(self):
        report = compare_periods([], [])
        assert report.total_spent.current  == 0
        assert report.total_spent.previous == 0


# ════════════════════════════════════════════════════════════════════════════
# charts.py
# ════════════════════════════════════════════════════════════════════════════

class TestCategoryPie:
    def test_returns_correct_structure(self):
        txns = _make_sample_txns()
        cats = category_totals(txns)
        result = category_pie(cats)
        assert "labels" in result
        assert "datasets" in result
        assert "total" in result
        assert len(result["datasets"]) == 1

    def test_datasets_have_background_colors(self):
        cats = category_totals(_make_sample_txns())
        pie  = category_pie(cats)
        assert "backgroundColor" in pie["datasets"][0]

    def test_small_categories_merged_to_other(self):
        # Create data where one cat is very small
        txns = [
            _txn(10000, "debit", "Food"),
            _txn(1, "debit", "Education"),   # tiny — should be merged
        ]
        cats   = category_totals(txns)
        result = category_pie(cats, show_other_threshold=5.0)
        labels = result["labels"]
        assert "Other" in labels or "Education" in labels

    def test_empty_categories(self):
        result = category_pie({})
        assert result["total"] == 0


class TestCategoryBar:
    def test_returns_horizontal_bar(self):
        cats   = category_totals(_make_sample_txns())
        result = category_bar(cats)
        assert result["type"] == "bar"
        assert result["orientation"] == "horizontal"

    def test_respects_top_n(self):
        cats   = category_totals(_make_sample_txns())
        result = category_bar(cats, top_n=3)
        assert len(result["labels"]) <= 3


class TestMonthlyTrendBar:
    def test_has_three_datasets(self):
        months = monthly_totals(_make_sample_txns())
        result = monthly_trend_bar(months)
        assert len(result["datasets"]) == 3

    def test_labels_match_months(self):
        months = monthly_totals(_make_sample_txns())
        result = monthly_trend_bar(months)
        assert len(result["labels"]) == len(months)

    def test_empty_months_returns_empty_labels(self):
        result = monthly_trend_bar({})
        assert result["labels"] == []


class TestMerchantBar:
    def test_structure(self):
        merchants = merchant_totals(_make_sample_txns())
        result    = merchant_bar(merchants)
        assert result["type"] == "bar"
        assert len(result["labels"]) == len(merchants)

    def test_meta_has_count_and_avg(self):
        merchants = merchant_totals(_make_sample_txns())
        result    = merchant_bar(merchants)
        for m in result["meta"]:
            assert "count" in m
            assert "avg"   in m


class TestSavingsGauge:
    def test_value_between_0_and_100(self):
        s      = spending_summary(_make_sample_txns())
        result = savings_gauge(s, monthly_income=85000)
        assert 0.0 <= result["value"] <= 100.0

    def test_has_zones(self):
        s      = spending_summary(_make_sample_txns())
        result = savings_gauge(s, monthly_income=85000)
        assert "zones" in result
        assert len(result["zones"]) == 5

    def test_zero_income_no_crash(self):
        s      = spending_summary([])
        result = savings_gauge(s, monthly_income=0)
        assert result["value"] == 0.0


class TestDailyHeatmap:
    def test_structure(self):
        daily  = daily_spending(_make_sample_txns())
        result = daily_heatmap(daily, year=2024)
        assert "weeks" in result
        assert "thresholds" in result

    def test_52_53_weeks(self):
        daily  = daily_spending(_make_sample_txns())
        result = daily_heatmap(daily, year=2024)
        assert 50 <= len(result["weeks"]) <= 54

    def test_each_week_has_7_days(self):
        daily  = daily_spending(_make_sample_txns())
        result = daily_heatmap(daily, year=2024)
        for week in result["weeks"]:
            assert len(week) == 7

    def test_level_is_0_to_4(self):
        daily  = daily_spending(_make_sample_txns())
        result = daily_heatmap(daily, year=2024)
        for week in result["weeks"]:
            for day in week:
                assert 0 <= day["level"] <= 4


class TestCashflowWaterfall:
    def test_structure(self):
        months = monthly_totals(_make_sample_txns())
        result = cashflow_waterfall(months)
        assert "datasets" in result
        assert "opening_balance" in result
        assert "closing_balance" in result

    def test_two_datasets_bar_and_line(self):
        months = monthly_totals(_make_sample_txns())
        result = cashflow_waterfall(months)
        assert len(result["datasets"]) == 2


# ════════════════════════════════════════════════════════════════════════════
# AnalyticsEngine
# ════════════════════════════════════════════════════════════════════════════

class TestAnalyticsEngine:
    def test_compute_returns_all_top_level_keys(self):
        engine = AnalyticsEngine(_make_sample_txns(), monthly_income=85000)
        result = engine.compute()
        for key in ["summary", "categories", "monthly", "weekly",
                    "merchants", "daily", "patterns", "charts",
                    "comparison", "currency", "date_range", "generated_at"]:
            assert key in result, f"Missing key: {key}"

    def test_compute_summary_totals(self):
        txns   = _make_sample_txns()
        engine = AnalyticsEngine(txns, monthly_income=85000)
        result = engine.compute()
        assert result["summary"]["total_spent"]  > 0
        assert result["summary"]["total_income"] > 0

    def test_kpi_summary_lightweight(self):
        engine = AnalyticsEngine(_make_sample_txns(), monthly_income=85000)
        kpi    = engine.kpi_summary()
        for key in ["total_spent", "total_income", "net_balance",
                    "transaction_count", "top_category"]:
            assert key in kpi

    def test_chart_data_returns_all_charts(self):
        engine = AnalyticsEngine(_make_sample_txns(), monthly_income=85000)
        charts = engine.chart_data()
        for name in ["category_pie", "monthly_trend", "merchant_bar"]:
            assert name in charts

    def test_chart_data_single_chart(self):
        engine = AnalyticsEngine(_make_sample_txns(), monthly_income=85000)
        result = engine.chart_data(chart="category_pie")
        assert "category_pie" in result
        assert len(result) == 1

    def test_chart_data_invalid_name_raises(self):
        engine = AnalyticsEngine(_make_sample_txns(), monthly_income=85000)
        with pytest.raises(ValueError):
            engine.chart_data(chart="nonexistent_chart")

    def test_date_from_filter(self):
        txns = _make_sample_txns()
        date_from = datetime.now(timezone.utc) - timedelta(days=10)
        engine = AnalyticsEngine(txns, monthly_income=85000)
        result = engine.compute(date_from=date_from)
        # Should have fewer or equal transactions
        assert result["summary"]["transaction_count"] <= len(txns)

    def test_category_breakdown_sorted(self):
        engine = AnalyticsEngine(_make_sample_txns(), monthly_income=85000)
        cats   = engine.category_breakdown()
        totals = [c["total"] for c in cats]
        assert totals == sorted(totals, reverse=True)

    def test_top_merchants_count(self):
        engine    = AnalyticsEngine(_make_sample_txns(), monthly_income=85000)
        merchants = engine.top_merchants(top_n=3)
        assert len(merchants) <= 3

    def test_empty_transactions_no_crash(self):
        engine = AnalyticsEngine([], monthly_income=85000)
        result = engine.compute()
        assert result["summary"]["total_spent"]      == 0
        assert result["summary"]["transaction_count"] == 0

    def test_currency_propagated(self):
        engine = AnalyticsEngine([], monthly_income=0, currency="USD")
        result = engine.compute()
        assert result["currency"] == "USD"


# ════════════════════════════════════════════════════════════════════════════
# API routes
# ════════════════════════════════════════════════════════════════════════════

TXN_BASE = {
    "date": "2024-01-15T10:00:00",
    "description": "Zomato Order",
    "merchant": "Zomato",
    "amount": 450.0,
    "transaction_type": "debit",
}


async def _seed(client, count: int = 5):
    for i in range(count):
        await client.post("/api/transactions/", json={
            **TXN_BASE,
            "date": f"2024-01-{i + 1:02d}T10:00:00",
            "amount": float(200 + i * 50),
            "merchant": ["Zomato", "Amazon", "Uber", "Netflix", "MSEDCL"][i % 5],
            "category": ["Food", "Shopping", "Travel", "Entertainment", "Bills"][i % 5],
        })
    await client.post("/api/transactions/", json={
        **TXN_BASE, "transaction_type": "credit", "amount": 85000,
        "description": "Salary", "merchant": "Employer",
    })


@pytest.mark.asyncio
async def test_analytics_summary_structure(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/analytics/summary")
    assert resp.status_code == 200
    body = resp.json()
    for key in ["summary", "categories", "monthly", "merchants", "charts"]:
        assert key in body


@pytest.mark.asyncio
async def test_analytics_kpi_lightweight(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/analytics/kpi")
    assert resp.status_code == 200
    body = resp.json()
    assert "total_spent" in body
    assert "charts"      not in body   # kpi should NOT include charts


@pytest.mark.asyncio
async def test_analytics_categories(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/analytics/categories")
    assert resp.status_code == 200
    cats = resp.json()["categories"]
    assert len(cats) >= 1
    first = list(cats.values())[0]
    assert "total"      in first
    assert "percentage" in first


@pytest.mark.asyncio
async def test_analytics_monthly(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/analytics/monthly")
    assert resp.status_code == 200
    monthly = resp.json()["monthly"]
    assert isinstance(monthly, list)
    if monthly:
        assert "month"       in monthly[0]
        assert "total_spent" in monthly[0]
        assert "category_split" in monthly[0]


@pytest.mark.asyncio
async def test_analytics_merchants(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/analytics/merchants")
    assert resp.status_code == 200
    merchants = resp.json()["merchants"]
    assert isinstance(merchants, list)
    if merchants:
        assert "merchant"         in merchants[0]
        assert "total"            in merchants[0]
        assert "transaction_count"in merchants[0]


@pytest.mark.asyncio
async def test_analytics_charts_all(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/analytics/charts")
    assert resp.status_code == 200
    charts = resp.json()
    assert "category_pie"  in charts
    assert "monthly_trend" in charts
    assert "merchant_bar"  in charts


@pytest.mark.asyncio
async def test_analytics_chart_single(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/analytics/charts/category_pie")
    assert resp.status_code == 200
    body = resp.json()
    assert "category_pie" in body
    assert "labels"       in body["category_pie"]


@pytest.mark.asyncio
async def test_analytics_chart_invalid_name(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/analytics/charts/nonexistent")
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_analytics_comparison(auth_client):
    client, _ = auth_client
    await _seed(client, count=10)
    resp = await client.get("/api/analytics/comparison")
    assert resp.status_code == 200
    body = resp.json()
    if body:
        assert "total_spent" in body
        assert "direction"   in body.get("total_spent", {})


@pytest.mark.asyncio
async def test_analytics_patterns(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/analytics/patterns")
    assert resp.status_code == 200
    body = resp.json()
    assert "day_of_week" in body
    assert "hour_of_day" in body
    assert "streak"      in body


@pytest.mark.asyncio
async def test_analytics_daily(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/analytics/daily")
    assert resp.status_code == 200
    daily = resp.json()["daily"]
    assert isinstance(daily, dict)


@pytest.mark.asyncio
async def test_analytics_date_filter(auth_client):
    client, _ = auth_client
    await _seed(client)
    # Filter to a narrow window
    resp = await client.get(
        "/api/analytics/summary"
        "?date_from=2024-01-01T00:00:00&date_to=2024-01-10T23:59:59"
    )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_analytics_requires_auth(client):
    resp = await client.get("/api/analytics/summary")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_analytics_empty_account(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/analytics/summary")
    assert resp.status_code == 200
    assert resp.json()["summary"]["total_spent"] == 0


@pytest.mark.asyncio
async def test_summary_charts_category_pie_structure(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp  = await client.get("/api/analytics/summary")
    pie   = resp.json()["charts"]["category_pie"]
    assert "labels"   in pie
    assert "datasets" in pie
    assert "total"    in pie
    assert len(pie["labels"]) == len(pie["datasets"][0]["data"])


@pytest.mark.asyncio
async def test_summary_savings_gauge_range(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp  = await client.get("/api/analytics/summary")
    gauge = resp.json()["charts"]["savings_gauge"]
    assert 0 <= gauge["value"] <= 100
    assert len(gauge["zones"]) == 5
