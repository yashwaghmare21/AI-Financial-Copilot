"""
services/insights.py — Backward-compatible shim.

Delegates to services/insight_engine/engine.py.
Legacy callers (generate_insights) continue to work.
"""
from __future__ import annotations
from models.schemas import AnalyticsSummary
from models.transaction import Transaction
from services.insight_engine import InsightEngine


def generate_insights(
    analytics:      AnalyticsSummary,
    monthly_income: float,
) -> list[dict]:
    """
    Legacy API — returns list[dict] for existing route compatibility.
    New callers should use InsightEngine directly.
    """
    return [
        {
            "type":    card.insight_type,
            "title":   card.title,
            "message": card.message,
            "icon":    card.icon,
            "priority":card.priority,
            "severity":card.severity,
            "source":  card.source_module,
            "metric_key":   card.metric_key,
            "metric_value": card.metric_value,
            "action_label": card.action_label,
        }
        for card in _from_analytics(analytics, monthly_income)
    ]


def _from_analytics(
    analytics:      AnalyticsSummary,
    monthly_income: float,
) -> list:
    """Bridge between old AnalyticsSummary schema and new InsightEngine."""
    from unittest.mock import MagicMock
    from models.transaction import TransactionType
    import datetime

    # Reconstruct minimal transactions from analytics data for the engine
    # This avoids changing the existing call sites while still using the new engine
    mock_txns = []

    # Build synthetic transactions from category breakdown
    for cat_item in analytics.category_breakdown:
        t = MagicMock()
        t.amount           = cat_item.total / max(cat_item.count, 1)
        t.transaction_type = TransactionType.DEBIT
        t.merchant         = cat_item.category
        t.description      = f"{cat_item.category} spending"
        t.date             = datetime.datetime.now()
        t.is_subscription  = cat_item.category == "Subscriptions"
        from models.transaction import Category
        try:
            t.category = Category(cat_item.category)
        except ValueError:
            t.category = Category.OTHER

        # Add count-many mock transactions
        for _ in range(min(cat_item.count, 5)):
            mock_txns.append(t)

    # Add income mock
    income_t = MagicMock()
    income_t.amount           = analytics.total_income
    income_t.transaction_type = TransactionType.CREDIT
    income_t.merchant         = "Income"
    income_t.description      = "Income"
    income_t.date             = datetime.datetime.now()
    income_t.is_subscription  = False
    from models.transaction import Category
    income_t.category = Category.TRANSFERS
    mock_txns.append(income_t)

    engine = InsightEngine(mock_txns, monthly_income=monthly_income)
    batch  = engine.generate()
    return batch.insights
