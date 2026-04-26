"""
services/health_score.py — Backward-compatible shim.

Delegates to services/health_engine/scorer.py.
Legacy callers (compute_health_score) continue to work.
New callers can import HealthScorer directly for the full HealthReport.
"""
from __future__ import annotations
from models.transaction import Transaction
from models.schemas import HealthScoreResponse, HealthScoreBreakdown
from services.health_engine import HealthScorer
from datetime import datetime, timezone


def compute_health_score(
    transactions:   list[Transaction],
    monthly_income: float,
    savings_goal:   float = 0.0,
) -> HealthScoreResponse:
    """
    Legacy-compatible health score.
    Returns the same HealthScoreResponse shape as before, sourced from the
    new 8-dimension engine.
    """
    scorer = HealthScorer(transactions, monthly_income=monthly_income, savings_goal=savings_goal)
    report = scorer.compute()

    dim_map = {d.key: d for d in report.dimensions}

    return HealthScoreResponse(
        score               = report.score,
        grade               = report.grade,
        savings_ratio       = dim_map.get("savings_rate",       type("", (), {"value": 0})()).value,
        subscription_burden = dim_map.get("subscription_burden",type("", (), {"value": 0})()).value,
        spending_volatility = dim_map.get("spending_volatility",type("", (), {"value": 0})()).value,
        breakdown           = HealthScoreBreakdown(
            savings_score       = round(dim_map.get("savings_rate",        type("", (), {"raw_score": 0})()).raw_score, 1),
            subscription_score  = round(dim_map.get("subscription_burden", type("", (), {"raw_score": 0})()).raw_score, 1),
            volatility_score    = round(dim_map.get("spending_volatility",  type("", (), {"raw_score": 0})()).raw_score, 1),
            debt_score          = round(dim_map.get("debt_bills_load",      type("", (), {"raw_score": 0})()).raw_score, 1),
        ),
        suggestions         = [sig for d in report.dimensions for sig in d.signals][:5],
        computed_at         = report.computed_at,
    )
