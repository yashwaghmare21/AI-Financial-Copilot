"""
services/subscription_engine/patterns.py

Pure statistical analysis of transaction gap sequences.

Exported
────────
  detect_cycle(gaps)         → CycleResult | None
  score_periodicity(gaps)    → float  (0–1 regularity confidence)
  amount_consistency(amounts)→ float  (0–1 consistency confidence)
  classify_gaps(gaps)        → GapClassification
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Optional


# ── Canonical billing cycle windows (days) ────────────────────────────────────

CYCLE_WINDOWS: dict[str, tuple[int, int]] = {
    "weekly":    (5,   9),
    "biweekly":  (12,  16),
    "monthly":   (26,  36),
    "quarterly": (85,  97),
    "annual":    (355, 375),
}

# Monthly-equivalent multipliers
CYCLE_MULTIPLIERS: dict[str, float] = {
    "weekly":    4.33,
    "biweekly":  2.17,
    "monthly":   1.0,
    "quarterly": 1 / 3,
    "annual":    1 / 12,
    "irregular": 1.0,
}


@dataclass
class CycleResult:
    """Result of cycle detection for a merchant's gap sequence."""
    cycle:          str     # "weekly" | "biweekly" | "monthly" | "quarterly" | "annual"
    avg_gap:        float   # mean gap in days
    std_gap:        float   # standard deviation of gaps
    cv:             float   # coefficient of variation = std / mean
    confidence:     float   # 0–1 detection confidence
    expected_gap:   int     # canonical centre of the detected window
    monthly_multiplier: float


@dataclass
class GapClassification:
    """Full statistical summary of a gap sequence."""
    gaps:           list[int]
    n:              int
    mean:           float
    median:         float
    std:            float
    cv:             float
    min_gap:        int
    max_gap:        int
    range_days:     int     # max - min
    outlier_count:  int     # gaps > 2*std from mean
    cycle:          Optional[CycleResult]


def detect_cycle(gaps: list[int]) -> Optional[CycleResult]:
    """
    Given a list of inter-transaction gap sizes (in days), determine whether
    they conform to a known billing cycle.

    Algorithm
    ─────────
    1. Compute mean and std of gaps.
    2. Check if mean falls in any known cycle window.
    3. Score confidence from coefficient of variation:
       - cv < 0.10  → very regular  → confidence 0.95+
       - cv < 0.20  → regular       → confidence 0.80+
       - cv < 0.35  → somewhat reg  → confidence 0.65+
       - cv >= 0.35 → irregular     → None

    Returns None if no cycle is detected with confidence ≥ 0.55.
    """
    if not gaps:
        return None

    n    = len(gaps)
    mean = sum(gaps) / n
    std  = statistics.stdev(gaps) if n >= 2 else 0.0
    cv   = std / mean if mean > 0 else 1.0

    # Reject highly irregular gaps early
    if cv > 0.40:
        return None

    # Find matching window
    for cycle_name, (lo, hi) in CYCLE_WINDOWS.items():
        if lo <= mean <= hi:
            # Confidence based on CV (lower CV = more regular = higher confidence)
            if cv < 0.05:
                confidence = 0.97
            elif cv < 0.10:
                confidence = 0.92
            elif cv < 0.20:
                confidence = 0.82
            elif cv < 0.30:
                confidence = 0.70
            else:
                confidence = 0.58

            # Reduce confidence if few data points
            if n == 2:
                confidence = min(confidence, 0.70)
            elif n == 3:
                confidence = min(confidence, 0.80)

            expected = (lo + hi) // 2
            return CycleResult(
                cycle               = cycle_name,
                avg_gap             = round(mean, 2),
                std_gap             = round(std, 2),
                cv                  = round(cv, 4),
                confidence          = round(confidence, 3),
                expected_gap        = expected,
                monthly_multiplier  = CYCLE_MULTIPLIERS[cycle_name],
            )

    return None


def score_periodicity(gaps: list[int]) -> float:
    """
    Score how periodic a gap sequence is, regardless of whether it matches
    a known cycle. Returns 0.0 (completely random) to 1.0 (perfectly regular).

    Formula: 1 - normalised_cv, clipped to [0, 1].
    """
    if not gaps:
        return 0.0
    if len(gaps) == 1:
        return 0.5   # can't tell from one gap

    mean = sum(gaps) / len(gaps)
    if mean == 0:
        return 0.0
    std  = statistics.stdev(gaps)
    cv   = std / mean

    # cv of 0 → score 1.0; cv of 0.5 → score 0.0
    return round(max(0.0, 1.0 - cv * 2), 3)


def amount_consistency(amounts: list[float]) -> float:
    """
    Score how consistent the payment amounts are across occurrences.
    1.0 = identical every time (e.g. fixed subscription).
    0.0 = completely random amounts.

    Uses the ratio of max/min to score — allows for small price increases.
    """
    if len(amounts) < 2:
        return 1.0

    mn = min(amounts)
    mx = max(amounts)
    if mn <= 0:
        return 0.0

    ratio = mx / mn
    # ratio 1.0 → score 1.0; ratio 2.0 → score 0.0
    score = max(0.0, 1.0 - (ratio - 1.0))
    return round(score, 3)


def classify_gaps(gaps: list[int]) -> GapClassification:
    """Full statistical profile of a gap sequence."""
    if not gaps:
        return GapClassification(
            gaps=[], n=0, mean=0, median=0, std=0, cv=0,
            min_gap=0, max_gap=0, range_days=0,
            outlier_count=0, cycle=None,
        )

    n      = len(gaps)
    mean   = sum(gaps) / n
    median = statistics.median(gaps)
    std    = statistics.stdev(gaps) if n >= 2 else 0.0
    cv     = std / mean if mean > 0 else 0.0

    # Count outliers (gaps > 2 std from mean)
    outlier_count = sum(1 for g in gaps if abs(g - mean) > 2 * std) if std > 0 else 0

    return GapClassification(
        gaps          = gaps,
        n             = n,
        mean          = round(mean, 2),
        median        = round(float(median), 2),
        std           = round(std, 2),
        cv            = round(cv, 4),
        min_gap       = min(gaps),
        max_gap       = max(gaps),
        range_days    = max(gaps) - min(gaps),
        outlier_count = outlier_count,
        cycle         = detect_cycle(gaps),
    )
