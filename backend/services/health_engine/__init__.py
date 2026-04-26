"""
services/health_engine — Financial health score computation.

Public API
──────────
  from services.health_engine import HealthScorer, HealthReport
  scorer = HealthScorer(transactions, monthly_income=85000)
  report = scorer.compute()
"""
from services.health_engine.scorer import HealthScorer, HealthReport
from services.health_engine.dimensions import (
    DimensionResult,
    score_savings_rate, score_emergency_readiness,
    score_subscription_burden, score_spending_volatility,
    score_debt_bills_load, score_income_stability,
    score_discretionary_control, score_budget_adherence,
)

__all__ = [
    "HealthScorer", "HealthReport", "DimensionResult",
    "score_savings_rate", "score_emergency_readiness",
    "score_subscription_burden", "score_spending_volatility",
    "score_debt_bills_load", "score_income_stability",
    "score_discretionary_control", "score_budget_adherence",
]
