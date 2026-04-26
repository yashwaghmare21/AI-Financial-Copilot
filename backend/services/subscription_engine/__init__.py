"""
services/subscription_engine — Recurring payment detection and portfolio analysis.

Public API
──────────
  from services.subscription_engine import (
      detect_all, detect_for_merchant, analyse_portfolio,
      DetectedSubscription, SubscriptionPortfolio,
  )
"""
from services.subscription_engine.detector import (
    detect_all,
    detect_for_merchant,
    DetectedSubscription,
)
from services.subscription_engine.analyser import (
    analyse_portfolio,
    SubscriptionPortfolio,
)
from services.subscription_engine.patterns import (
    detect_cycle,
    score_periodicity,
    amount_consistency,
    classify_gaps,
    CycleResult,
    CYCLE_WINDOWS,
    CYCLE_MULTIPLIERS,
)
from services.subscription_engine.predictor import (
    predict_next_billing,
    detect_churn,
    days_until_next_charge,
)

__all__ = [
    "detect_all", "detect_for_merchant", "DetectedSubscription",
    "analyse_portfolio", "SubscriptionPortfolio",
    "detect_cycle", "score_periodicity", "amount_consistency", "classify_gaps",
    "CycleResult", "CYCLE_WINDOWS", "CYCLE_MULTIPLIERS",
    "predict_next_billing", "detect_churn", "days_until_next_charge",
]
