"""
services/subscription_detector.py — Backward-compatible shim.

Delegates to the new services/subscription_engine package.
Legacy callers still work; new callers should import directly from
services.subscription_engine.
"""
from __future__ import annotations
from models.transaction import Transaction
from services.subscription_engine.detector import detect_all, DetectedSubscription


def detect_subscriptions(
    transactions: list[Transaction],
    currency: str = "INR",
) -> list[dict]:
    """
    Legacy API — returns plain dicts compatible with old callers.
    New callers: use detect_all() for full DetectedSubscription objects.
    """
    detected = detect_all(transactions, currency=currency)
    return [
        {
            "merchant":      d.merchant,
            "frequency":     d.cycle,
            "avg_amount":    d.avg_amount,
            "monthly_cost":  d.monthly_equivalent,
            "last_charged":  d.last_charged.isoformat(),
            "occurrences":   d.occurrence_count,
            "category":      d.category,
            "confidence":    d.confidence,
            "next_billing":  d.next_billing_date.isoformat() if d.next_billing_date else None,
        }
        for d in detected
    ]
