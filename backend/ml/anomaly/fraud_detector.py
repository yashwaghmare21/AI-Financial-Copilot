"""
ml/anomaly/fraud_detector.py — Backward-compatible shim.

Delegates to ml/anomaly/ensemble.py (new engine).
Legacy callers (score_transactions, get_flagged) continue to work.
"""
from __future__ import annotations
from models.transaction import Transaction
from ml.anomaly.ensemble import score_batch


def score_transactions(transactions: list[Transaction]) -> list[dict]:
    """
    Legacy API — returns list[dict] compatible with old callers.
    New callers: use score_batch() for full FraudResult objects.
    """
    results = score_batch(transactions)
    return [
        {
            "transaction_id": r.transaction_id,
            "fraud_score":    r.composite_score,
            "flagged":        r.is_flagged,
            "risk_level":     r.risk_level,
            "triggered":      r.triggered_signals,
        }
        for r in results
    ]


def get_flagged(transactions: list[Transaction]) -> list[dict]:
    """Return only transactions with composite_score >= 0.5."""
    return [r for r in score_transactions(transactions) if r.get("flagged")]
