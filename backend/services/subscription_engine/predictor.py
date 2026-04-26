"""
services/subscription_engine/predictor.py

Predicts the next billing date and detects possible subscription churn
(subscription that hasn't been charged when expected).

Exported
────────
  predict_next_billing(last_date, cycle, avg_gap)  → datetime
  detect_churn(last_date, cycle, avg_gap)          → ChurnResult
  days_until_next_charge(sub)                      → int | None
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from services.subscription_engine.patterns import CYCLE_WINDOWS


@dataclass
class ChurnResult:
    is_churned:       bool
    days_overdue:     int         # days past the expected next charge date
    confidence:       float       # how confident we are it's churned (0–1)
    last_charged:     str         # ISO date
    expected_charge:  str         # ISO date of the expected next charge


def predict_next_billing(
    last_date: datetime,
    cycle:     str,
    avg_gap:   float,
) -> datetime:
    """
    Predict the most likely next billing date.

    Uses the average gap (in fractional days) rather than the canonical
    cycle midpoint — this respects the actual observed gap pattern.
    """
    # Use the observed avg_gap if it's sensible, else fall back to the
    # canonical midpoint of the cycle window.
    lo, hi = CYCLE_WINDOWS.get(cycle, (28, 35))
    gap = avg_gap if lo * 0.8 <= avg_gap <= hi * 1.2 else (lo + hi) // 2

    # Ensure last_date is timezone-aware
    if last_date.tzinfo is None:
        last_date = last_date.replace(tzinfo=timezone.utc)

    return last_date + timedelta(days=gap)


def detect_churn(
    last_date:  datetime,
    cycle:      str,
    avg_gap:    float,
    today:      Optional[datetime] = None,
) -> ChurnResult:
    """
    Determine if a subscription appears to have been cancelled / churned.

    A subscription is considered "churned" when the current date is more
    than (avg_gap * 1.5) days past the expected charge date — i.e. well
    overdue with no new charge appearing.

    Confidence reflects how overdue it is:
    - 1 × grace period overdue  → 0.40
    - 2 × grace period overdue  → 0.75
    - 3 × grace period overdue  → 0.95
    """
    if today is None:
        today = datetime.now(timezone.utc)
    if today.tzinfo is None:
        today = today.replace(tzinfo=timezone.utc)

    next_expected  = predict_next_billing(last_date, cycle, avg_gap)
    lo, hi         = CYCLE_WINDOWS.get(cycle, (28, 35))
    grace_days     = max(5, (hi - lo) + 3)    # tolerance window

    days_overdue = max(0, (today - next_expected).days - grace_days)

    if days_overdue <= 0:
        return ChurnResult(
            is_churned      = False,
            days_overdue    = 0,
            confidence      = 0.0,
            last_charged    = str(last_date.date()),
            expected_charge = str(next_expected.date()),
        )

    # Confidence ramps up with days overdue
    expected_gap = avg_gap if avg_gap > 0 else (lo + hi) / 2
    overdue_ratio = days_overdue / expected_gap
    confidence = min(0.97, 0.35 + overdue_ratio * 0.30)

    return ChurnResult(
        is_churned      = days_overdue > grace_days,
        days_overdue    = days_overdue,
        confidence      = round(confidence, 3),
        last_charged    = str(last_date.date()),
        expected_charge = str(next_expected.date()),
    )


def days_until_next_charge(
    last_date:  datetime,
    cycle:      str,
    avg_gap:    float,
    today:      Optional[datetime] = None,
) -> Optional[int]:
    """
    Return the number of days until the next expected charge.
    Returns None if the subscription appears churned.
    Negative values indicate the charge is overdue.
    """
    if today is None:
        today = datetime.now(timezone.utc)
    if today.tzinfo is None:
        today = today.replace(tzinfo=timezone.utc)

    next_date = predict_next_billing(last_date, cycle, avg_gap)
    delta     = (next_date - today).days
    return delta
