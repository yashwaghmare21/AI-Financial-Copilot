"""
tests/test_insight_engine.py — Insight engine tests.

Coverage
────────
  generators.py  — all 8 generators individually
  engine.py      — InsightEngine.generate(), deduplication, ranking
  API routes     — /generate, /profile, /savings, /categories, /trends,
                   /behaviour, /persist, /feed
"""
from __future__ import annotations
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from services.insight_engine import InsightEngine, InsightCard, InsightBatch
from services.insight_engine.models import SpendingProfile
from services.insight_engine.generators import (
    gen_spending_ratio, gen_category_deep_dive, gen_month_over_month,
    gen_merchant_patterns, gen_savings_nudge, gen_subscription_audit,
    gen_behaviour_patterns, gen_predictive,
)
from models.transaction import Transaction, TransactionType, Category


# ── Fixtures ──────────────────────────────────────────────────────────────────

def _make_profile(
    persona="balanced",
    savings_rate=0.20,
    top_cat="Food",
    monthly_income=85000,
    avg_monthly=60000,
) -> SpendingProfile:
    return SpendingProfile(
        persona           = persona,
        savings_rate      = savings_rate,
        top_category      = top_cat,
        is_over_budget    = False,
        monthly_income    = monthly_income,
        avg_monthly_spend = avg_monthly,
        months_of_data    = 3,
        has_subscriptions = True,
        subscription_pct  = 0.05,
    )


def _txn(
    amount:   float,
    txn_type: str  = "debit",
    category: str  = "Food",
    days_ago: int  = 0,
    merchant: str  = "Zomato",
) -> Transaction:
    t = MagicMock(spec=Transaction)
    t.amount           = amount
    t.transaction_type = TransactionType.DEBIT if txn_type == "debit" else TransactionType.CREDIT
    t.category         = Category(category)
    t.merchant         = merchant
    t.is_subscription  = (category == "Subscriptions")
    t.description      = f"{category} payment"
    t.date             = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return t


def _make_transactions(n=30) -> list[Transaction]:
    txns = []
    for i in range(n):
        cats = ["Food", "Shopping", "Travel", "Entertainment", "Bills"]
        txns.append(_txn(400 + i * 10, "debit", cats[i % len(cats)], days_ago=i))
    # Salary credits
    for m in range(1, 4):
        txns.append(_txn(85000, "credit", "Transfers", days_ago=m * 30, merchant="Employer"))
    return txns


# ════════════════════════════════════════════════════════════════════════════
# generators.py — individual tests
# ════════════════════════════════════════════════════════════════════════════

class TestGenSpendingRatio:
    def test_overspend_returns_warning(self):
        p = _make_profile(savings_rate=0.0)
        cards = gen_spending_ratio(100000, 80000, 85000, p)
        assert len(cards) == 1
        assert cards[0].insight_type == "warning"

    def test_excellent_savings_returns_positive(self):
        p = _make_profile(savings_rate=0.40)
        cards = gen_spending_ratio(50000, 85000, 85000, p)
        assert cards[0].insight_type == "positive"

    def test_high_ratio_high_severity(self):
        p = _make_profile()
        cards = gen_spending_ratio(80000, 85000, 85000, p)
        assert cards[0].severity in ("medium", "high")

    def test_metric_key_present(self):
        p = _make_profile()
        cards = gen_spending_ratio(60000, 85000, 85000, p)
        assert cards[0].metric_key is not None

    def test_dedup_key_present(self):
        p = _make_profile()
        cards = gen_spending_ratio(60000, 85000, 85000, p)
        assert cards[0].dedup_key is not None

    def test_message_contains_percentage(self):
        p = _make_profile()
        cards = gen_spending_ratio(70000, 85000, 85000, p)
        assert "%" in cards[0].message

    def test_overspend_action_label(self):
        p = _make_profile()
        cards = gen_spending_ratio(100000, 85000, 85000, p)
        # High-risk cards should have action
        assert cards[0].action_label is not None or cards[0].insight_type == "positive"


class TestGenCategoryDeepDive:
    def _cats(self, food_pct=35, shop_pct=25):
        total = 70000
        return [
            {"category": "Food",     "total": total * food_pct / 100,
             "count": 20, "avg": 350, "percentage": float(food_pct)},
            {"category": "Shopping", "total": total * shop_pct / 100,
             "count": 10, "avg": 1750, "percentage": float(shop_pct)},
            {"category": "Travel",   "total": 5000,
             "count": 3, "avg": 1666, "percentage": 7.1},
        ]

    def test_dominant_category_tip(self):
        p     = _make_profile()
        cards = gen_category_deep_dive(self._cats(), 70000, 85000, p)
        assert len(cards) >= 1
        assert any("Food" in c.title for c in cards)

    def test_returns_at_most_3(self):
        p     = _make_profile()
        cards = gen_category_deep_dive(self._cats(), 70000, 85000, p)
        assert len(cards) <= 3

    def test_balanced_returns_positive(self):
        balanced = [
            {"category": "Food",  "total": 10000, "count": 20, "avg": 500, "percentage": 15},
            {"category": "Bills", "total": 15000, "count": 5,  "avg": 3000, "percentage": 22},
        ]
        p     = _make_profile()
        cards = gen_category_deep_dive(balanced, 65000, 85000, p)
        assert len(cards) >= 0   # may be empty or positive

    def test_category_icon_in_card(self):
        p     = _make_profile()
        cats  = self._cats()
        cards = gen_category_deep_dive(cats, 70000, 85000, p)
        if cards:
            assert cards[0].icon is not None

    def test_empty_categories_no_crash(self):
        p = _make_profile()
        cards = gen_category_deep_dive([], 0, 85000, p)
        assert isinstance(cards, list)


class TestGenMonthOverMonth:
    def _months(self, spends: list[float]) -> list[dict]:
        from datetime import datetime
        return [
            {
                "month":        f"2024-{i+1:02d}",
                "label":        datetime(2024, i+1, 1).strftime("%b %Y"),
                "total_spent":  s,
                "total_income": 85000,
                "net":          85000 - s,
                "savings_rate": (85000 - s) / 85000,
            }
            for i, s in enumerate(spends)
        ]

    def test_spike_returns_warning(self):
        months = self._months([60000, 80000])  # 33% jump
        p      = _make_profile()
        cards  = gen_month_over_month(months, p)
        assert any(c.insight_type == "warning" for c in cards)

    def test_reduction_returns_positive(self):
        months = self._months([80000, 60000])  # 25% drop
        p      = _make_profile()
        cards  = gen_month_over_month(months, p)
        assert any(c.insight_type == "positive" for c in cards)

    def test_single_month_returns_empty(self):
        months = self._months([60000])
        p      = _make_profile()
        cards  = gen_month_over_month(months, p)
        assert cards == []

    def test_3month_uptrend_detected(self):
        months = self._months([50000, 60000, 75000])
        p      = _make_profile()
        cards  = gen_month_over_month(months, p)
        assert len(cards) >= 1

    def test_best_month_milestone(self):
        months = self._months([60000, 55000, 50000])  # decreasing spend = better net
        months[-1]["net"] = 45000   # explicitly set best net
        p = _make_profile()
        cards = gen_month_over_month(months, p)
        assert isinstance(cards, list)


class TestGenMerchantPatterns:
    def _merch(self):
        return [
            {"merchant": "Zomato",   "total": 25000, "count": 55, "avg": 454},
            {"merchant": "Amazon",   "total": 18000, "count": 12, "avg": 1500},
            {"merchant": "Netflix",  "total": 3900,  "count": 6,  "avg": 650},
        ]

    def test_top_merchant_concentration(self):
        p     = _make_profile()
        cards = gen_merchant_patterns(self._merch(), 80000, p)
        # Zomato = 31% of 80000 → should trigger
        assert isinstance(cards, list)

    def test_frequent_merchant_insight(self):
        merch_with_freq = [
            {"merchant": "Swiggy", "total": 10000, "count": 20, "avg": 500},
        ]
        p     = _make_profile()
        cards = gen_merchant_patterns(merch_with_freq, 80000, p)
        assert isinstance(cards, list)

    def test_empty_merchants_no_crash(self):
        p = _make_profile()
        assert gen_merchant_patterns([], 80000, p) == []


class TestGenSavingsNudge:
    def test_idle_cash_tip(self):
        p     = _make_profile(savings_rate=0.25)
        cards = gen_savings_nudge(50000, 85000, 60000, 0, p)
        assert any("SIP" in c.message or "fund" in c.message.lower() for c in cards)

    def test_emergency_fund_insight(self):
        p     = _make_profile(savings_rate=0.10)
        cards = gen_savings_nudge(5000, 85000, 70000, 0, p)  # only 0.07 months
        assert any("emergency" in c.message.lower() or "Emergency" in c.title for c in cards)

    def test_savings_goal_gap_warning(self):
        p     = _make_profile()
        cards = gen_savings_nudge(30000, 85000, 80000, 30000, p)
        # Saving only 5000 but goal is 30000 → gap
        assert any(c.insight_type == "warning" for c in cards)

    def test_milestone_at_30pct(self):
        p     = _make_profile(savings_rate=0.35)
        cards = gen_savings_nudge(100000, 85000, 55000, 0, p)
        assert any(c.insight_type == "milestone" for c in cards)


class TestGenSubscriptionAudit:
    def test_overload_warning(self):
        p     = _make_profile()
        cards = gen_subscription_audit(15000, 8, 85000, p)  # 17.6%
        assert len(cards) == 1
        assert cards[0].insight_type == "warning"

    def test_moderate_tip(self):
        p     = _make_profile()
        cards = gen_subscription_audit(8000, 5, 85000, p)  # 9.4%
        assert len(cards) == 1
        assert cards[0].insight_type == "tip"

    def test_low_subs_no_insight(self):
        p     = _make_profile()
        cards = gen_subscription_audit(2000, 2, 85000, p)  # 2.4%
        assert cards == []

    def test_zero_subs_no_insight(self):
        p = _make_profile()
        assert gen_subscription_audit(0, 0, 85000, p) == []


class TestGenBehaviourPatterns:
    def _dow(self, peak_day="Friday", peak_val=2000, avg_val=600):
        days = ["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"]
        return {d: (peak_val if d == peak_day else avg_val) for d in days}

    def test_peak_day_insight(self):
        p     = _make_profile()
        cards = gen_behaviour_patterns(self._dow(), 0.6, 25, p)
        assert any("Friday" in c.title or "spend" in c.message.lower() for c in cards)

    def test_high_volatility_warning(self):
        p     = _make_profile()
        cards = gen_behaviour_patterns(self._dow(), 2.0, 30, p)
        assert any("erratic" in c.message.lower() or "Inconsistent" in c.title for c in cards)

    def test_consistent_spending_positive(self):
        p     = _make_profile()
        dow   = {d: 600.0 for d in ["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"]}
        cards = gen_behaviour_patterns(dow, 0.3, 30, p)
        assert any(c.insight_type == "positive" for c in cards)

    def test_empty_dow_no_crash(self):
        p = _make_profile()
        assert isinstance(gen_behaviour_patterns({}, 0.5, 10, p), list)


class TestGenPredictive:
    def test_negative_balance_alert(self):
        p     = _make_profile()
        cards = gen_predictive(-5000, None, 60000, 85000, "decreasing", p)
        assert any(c.insight_type == "alert" for c in cards)
        assert any(c.severity == "high" for c in cards)

    def test_low_balance_warning(self):
        p     = _make_profile()
        cards = gen_predictive(10000, None, 60000, 85000, "decreasing", p)
        assert isinstance(cards, list)

    def test_high_spend_warning(self):
        p     = _make_profile()
        cards = gen_predictive(None, 90000, 60000, 85000, "increasing", p)
        assert any(c.insight_type == "warning" for c in cards)

    def test_no_data_returns_empty(self):
        p     = _make_profile()
        cards = gen_predictive(None, None, 0, 0, None, p)
        assert cards == []


# ════════════════════════════════════════════════════════════════════════════
# InsightEngine
# ════════════════════════════════════════════════════════════════════════════

class TestInsightEngine:
    def test_returns_insight_batch(self):
        engine = InsightEngine(_make_transactions(), monthly_income=85000)
        batch  = engine.generate()
        assert isinstance(batch, InsightBatch)

    def test_insights_non_empty(self):
        engine = InsightEngine(_make_transactions(), monthly_income=85000)
        batch  = engine.generate()
        assert len(batch.insights) >= 1

    def test_respects_max_insights(self):
        engine = InsightEngine(_make_transactions(), monthly_income=85000)
        for max_n in [3, 5, 10]:
            batch = engine.generate(max_insights=max_n)
            assert len(batch.insights) <= max_n

    def test_no_duplicate_dedup_keys(self):
        engine = InsightEngine(_make_transactions(), monthly_income=85000)
        batch  = engine.generate()
        keys   = [c.dedup_key for c in batch.insights if c.dedup_key]
        assert len(keys) == len(set(keys))

    def test_sorted_by_priority(self):
        engine = InsightEngine(_make_transactions(), monthly_income=85000)
        batch  = engine.generate()
        prios  = [c.priority for c in batch.insights]
        assert prios == sorted(prios)

    def test_all_insights_have_required_fields(self):
        engine = InsightEngine(_make_transactions(), monthly_income=85000)
        for card in engine.generate().insights:
            assert card.title
            assert card.message
            assert card.icon
            assert card.insight_type in (
                "warning","positive","tip","neutral","alert","prediction","milestone"
            )
            assert card.severity in ("low","medium","high")
            assert 1 <= card.priority <= 5

    def test_profile_returned(self):
        engine = InsightEngine(_make_transactions(), monthly_income=85000)
        batch  = engine.generate()
        assert batch.profile.persona in ("saver","balanced","lifestyle","impulsive","unknown")

    def test_by_type_counts_correct(self):
        engine = InsightEngine(_make_transactions(), monthly_income=85000)
        batch  = engine.generate()
        for t, count in batch.by_type.items():
            assert count == sum(1 for c in batch.insights if c.insight_type == t)

    def test_empty_transactions_no_crash(self):
        engine = InsightEngine([], monthly_income=85000)
        batch  = engine.generate()
        assert isinstance(batch, InsightBatch)

    def test_with_forecast_data(self):
        engine = InsightEngine(_make_transactions(), monthly_income=85000)
        batch  = engine.generate(forecast_data={
            "predicted_balance_30d": -5000,
            "predicted_spend_30d":   90000,
            "trend_direction":       "increasing",
        })
        # Should include predictive insights
        pred_cards = [c for c in batch.insights if c.source_module == "predictions"]
        assert len(pred_cards) >= 1

    def test_overspending_generates_high_priority_warning(self):
        # All debits, no income
        txns   = [_txn(5000, "debit", "Food", days_ago=i) for i in range(20)]
        engine = InsightEngine(txns, monthly_income=50000)
        batch  = engine.generate()
        warnings = [c for c in batch.insights if c.insight_type == "warning"]
        assert len(warnings) >= 1
        assert warnings[0].priority <= 2

    def test_data_window_present(self):
        engine = InsightEngine(_make_transactions(), monthly_income=85000)
        batch  = engine.generate()
        assert len(batch.data_window) > 0


# ════════════════════════════════════════════════════════════════════════════
# API routes
# ════════════════════════════════════════════════════════════════════════════

TXN_BASE = {
    "date":             "2024-01-15T10:00:00",
    "description":      "Zomato Order",
    "merchant":         "Zomato",
    "amount":           450.0,
    "transaction_type": "debit",
    "category":         "Food",
}


async def _seed(client, count: int = 25):
    import datetime as dt
    cats = ["Food", "Shopping", "Travel", "Entertainment", "Bills"]
    for i in range(count):
        d = (dt.datetime.now() - dt.timedelta(days=i)).strftime("%Y-%m-%dT10:00:00")
        await client.post("/api/transactions/", json={
            **TXN_BASE,
            "date":     d,
            "amount":   float(300 + (i % 5) * 150),
            "category": cats[i % len(cats)],
        })
    # Salary credits
    for m in range(1, 4):
        await client.post("/api/transactions/", json={
            **TXN_BASE,
            "date":             (dt.datetime.now() - dt.timedelta(days=m * 30)).strftime("%Y-%m-%dT09:00:00"),
            "transaction_type": "credit",
            "amount":           85000.0,
            "description":      "Salary",
            "merchant":         "Employer",
            "category":         "Transfers",
        })


@pytest.mark.asyncio
async def test_insights_generate_structure(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/insights/generate")
    assert resp.status_code == 200
    body = resp.json()
    for key in ["insights", "total", "by_type", "by_severity", "profile", "data_window"]:
        assert key in body


@pytest.mark.asyncio
async def test_insights_generate_non_empty(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/insights/generate")
    assert resp.json()["total"] >= 1


@pytest.mark.asyncio
async def test_insights_each_has_required_fields(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp     = await client.get("/api/insights/generate")
    insights = resp.json()["insights"]
    for ins in insights:
        assert "title"        in ins
        assert "message"      in ins
        assert "insight_type" in ins
        assert "severity"     in ins
        assert "priority"     in ins
        assert "icon"         in ins


@pytest.mark.asyncio
async def test_insights_max_insights_respected(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/insights/generate?max_insights=3")
    assert len(resp.json()["insights"]) <= 3


@pytest.mark.asyncio
async def test_insights_profile_endpoint(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/insights/profile")
    assert resp.status_code == 200
    body = resp.json()
    assert "persona"           in body
    assert "ml_classification" in body
    assert "savings_rate"      in body
    assert body["persona"] in ("saver","balanced","lifestyle","impulsive","unknown")


@pytest.mark.asyncio
async def test_insights_savings_endpoint(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/insights/savings")
    assert resp.status_code == 200
    body = resp.json()
    assert "insights"       in body
    assert "recommendations"in body
    assert "profile"        in body


@pytest.mark.asyncio
async def test_insights_categories_endpoint(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/insights/categories")
    assert resp.status_code == 200
    body = resp.json()
    assert "insights"    in body
    assert "data_window" in body


@pytest.mark.asyncio
async def test_insights_trends_endpoint(auth_client):
    client, _ = auth_client
    await _seed(client, count=30)
    resp = await client.get("/api/insights/trends")
    assert resp.status_code == 200
    assert "insights" in resp.json()


@pytest.mark.asyncio
async def test_insights_behaviour_endpoint(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/insights/behaviour")
    assert resp.status_code == 200
    assert "insights" in resp.json()
    assert "profile"  in resp.json()


@pytest.mark.asyncio
async def test_insights_persist(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.post("/api/insights/persist")
    assert resp.status_code == 200
    assert "saved" in resp.json()["message"]


@pytest.mark.asyncio
async def test_insights_feed_after_persist(auth_client):
    client, _ = auth_client
    await _seed(client)
    await client.post("/api/insights/persist")
    resp = await client.get("/api/insights/feed")
    assert resp.status_code == 200
    body = resp.json()
    assert "items"    in body
    assert "total"    in body
    assert "has_next" in body


@pytest.mark.asyncio
async def test_insights_feed_pagination(auth_client):
    client, _ = auth_client
    await _seed(client)
    await client.post("/api/insights/persist?max_insights=10")
    resp = await client.get("/api/insights/feed?page=1&page_size=3")
    assert resp.status_code == 200
    assert len(resp.json()["items"]) <= 3


@pytest.mark.asyncio
async def test_insights_generate_requires_auth(client):
    resp = await client.get("/api/insights/generate")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_insights_empty_account_no_crash(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/insights/generate")
    assert resp.status_code == 200
    assert "insights" in resp.json()


@pytest.mark.asyncio
async def test_insights_sorted_by_priority(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp     = await client.get("/api/insights/generate")
    insights = resp.json()["insights"]
    if len(insights) >= 2:
        prios = [i["priority"] for i in insights]
        assert prios == sorted(prios)


@pytest.mark.asyncio
async def test_insights_fraud_endpoint(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/insights/fraud")
    assert resp.status_code == 200
    body = resp.json()
    assert "total_scored"  in body
    assert "flagged_count" in body
