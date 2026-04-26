"""
ml/forecasting/anomaly_detector.py

Detects spending anomalies by comparing actuals against model predictions.
Used to flag days/weeks with unexpected spending spikes or drops.

Exported
────────
  SpendingAnomaly            (dataclass)
  detect_anomalies(transactions, threshold_z) → list[SpendingAnomaly]
  detect_upcoming_risk(forecast_points)       → list[RiskDay]
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Optional

import numpy as np


@dataclass
class SpendingAnomaly:
    """A detected spending anomaly in historical data."""
    date:        str
    actual:      float
    expected:    float
    deviation:   float   # actual - expected
    z_score:     float   # standard deviations from mean
    severity:    str     # "mild" | "moderate" | "severe"
    direction:   str     # "spike" | "drop"
    description: str


@dataclass
class RiskDay:
    """A future date with elevated spending risk."""
    date:            str
    predicted:       float
    predicted_upper: float
    risk_level:      str     # "elevated" | "high"
    reason:          str


def detect_anomalies(
    daily_actuals:  dict[str, float],   # {ISO date: actual spend}
    threshold_z:    float = 2.0,
) -> list[SpendingAnomaly]:
    """
    Detect anomalous spending days using Z-score method.

    A day is anomalous if its spend is > threshold_z standard deviations
    from the rolling 14-day mean.

    Parameters
    ──────────
    daily_actuals : {YYYY-MM-DD: float} dict of actual daily spend
    threshold_z   : z-score threshold (default 2.0 = ~5% false positive rate)
    """
    if len(daily_actuals) < 7:
        return []

    dates  = sorted(daily_actuals.keys())
    values = [daily_actuals[d] for d in dates]

    if len(values) < 7:
        return []

    mean  = np.mean(values)
    std   = np.std(values)

    if std < 0.01:
        return []

    anomalies: list[SpendingAnomaly] = []
    window = 14   # rolling window size

    for i, (day, actual) in enumerate(zip(dates, values)):
        # Rolling window: use up to `window` preceding days
        window_vals = values[max(0, i - window): i]
        if len(window_vals) < 5:
            continue

        roll_mean = np.mean(window_vals)
        roll_std  = np.std(window_vals)

        if roll_std < 0.01:
            continue

        z = (actual - roll_mean) / roll_std

        if abs(z) < threshold_z:
            continue

        direction = "spike" if z > 0 else "drop"
        if abs(z) >= 3.5:
            severity = "severe"
        elif abs(z) >= 2.5:
            severity = "moderate"
        else:
            severity = "mild"

        desc = (
            f"Spending on {day} was ₹{actual:,.0f} — "
            f"{'significantly above' if z > 0 else 'significantly below'} "
            f"the 14-day average of ₹{roll_mean:,.0f}."
        )

        anomalies.append(SpendingAnomaly(
            date        = day,
            actual      = round(actual, 2),
            expected    = round(roll_mean, 2),
            deviation   = round(actual - roll_mean, 2),
            z_score     = round(z, 3),
            severity    = severity,
            direction   = direction,
            description = desc,
        ))

    # Sort by severity (severe first), then date (recent first)
    severity_order = {"severe": 0, "moderate": 1, "mild": 2}
    return sorted(anomalies,
                  key=lambda a: (severity_order[a.severity], a.date),
                  reverse=False)[:10]   # cap at 10 anomalies


def detect_upcoming_risk(
    forecast_points: list,   # list of ForecastPoint objects
    avg_daily_spend: float,
) -> list[RiskDay]:
    """
    Identify future days where predicted spending is elevated.

    A day is flagged as elevated risk if:
    - Its upper confidence bound exceeds avg_daily * 2.0 (high risk)
    - Its central prediction exceeds avg_daily * 1.5 (elevated risk)
    """
    if avg_daily_spend <= 0:
        return []

    risk_days: list[RiskDay] = []
    for p in forecast_points:
        yhat        = p.yhat
        yhat_upper  = p.yhat_upper

        if yhat > avg_daily_spend * 1.5 or yhat_upper > avg_daily_spend * 2.0:
            risk_level = "high" if yhat > avg_daily_spend * 2.0 else "elevated"
            reason = (
                f"Predicted spend ₹{yhat:,.0f} is "
                f"{yhat / avg_daily_spend:.1f}× your daily average."
            )
            risk_days.append(RiskDay(
                date            = p.date,
                predicted       = round(yhat, 2),
                predicted_upper = round(yhat_upper, 2),
                risk_level      = risk_level,
                reason          = reason,
            ))

    return risk_days
