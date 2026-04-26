"""
ml/forecasting/linear_fallback.py

Statistical fallback used when:
  - Prophet is not installed
  - Fewer than 14 days of data (Prophet requirement)
  - Prophet raises an unexpected error

Uses Ordinary Least Squares (OLS) linear regression from numpy,
with prediction intervals computed from residual standard error.

Exported
────────
  linear_forecast_balance(transactions, horizon)  → ProphetForecastResult
  linear_forecast_spending(transactions, horizon) → SpendingForecastResult
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Optional

import numpy as np

from models.transaction import Transaction, TransactionType
from ml.forecasting.prophet_model import (
    ForecastPoint, ProphetForecastResult, SpendingForecastResult,
)
from ml.forecasting.feature_engineer import build_daily_series


def _linear_fit(x: np.ndarray, y: np.ndarray) -> tuple[float, float, float]:
    """
    OLS linear fit y = a + b*x.
    Returns (intercept, slope, residual_std).
    """
    n = len(x)
    if n < 2:
        return float(y[0]) if n else 0.0, 0.0, 0.0

    x_mean = x.mean()
    y_mean = y.mean()
    b = np.sum((x - x_mean) * (y - y_mean)) / (np.sum((x - x_mean) ** 2) + 1e-9)
    a = y_mean - b * x_mean

    residuals = y - (a + b * x)
    s = float(np.std(residuals))

    return float(a), float(b), s


def linear_forecast_balance(
    transactions: list[Transaction],
    horizon:      int   = 30,
    ci_width:     float = 0.80,
) -> ProphetForecastResult:
    """Linear regression on cumulative balance with prediction intervals."""
    data     = build_daily_series(transactions)
    bal_df   = data.balance_df

    if bal_df.empty:
        start    = date.today()
        balance  = 0.0
        slope    = 0.0
        std_resid = 0.0
        last_date = str(start - timedelta(days=1))
    else:
        x = np.arange(len(bal_df), dtype=float)
        y = bal_df["y"].values.astype(float)
        a, slope, std_resid = _linear_fit(x, y)
        balance   = float(y[-1])
        last_date = str(bal_df["ds"].max().date())
        start     = bal_df["ds"].max().date() + timedelta(days=1)

    # z-score for CI (80% → z ≈ 1.28, 90% → 1.645, 95% → 1.96)
    import math
    z = math.sqrt(2) * _erfinv(ci_width)

    points: list[ForecastPoint] = []
    for i in range(horizon):
        day = start + timedelta(days=i)
        n_offset = len(bal_df) + i if not bal_df.empty else i
        yhat     = balance + slope * (i + 1)
        # Spread grows with forecast horizon
        spread   = std_resid * math.sqrt(i + 1) * z
        points.append(ForecastPoint(
            date       = str(day),
            yhat       = round(yhat, 2),
            yhat_lower = round(yhat - spread, 2),
            yhat_upper = round(yhat + spread, 2),
            trend      = round(yhat, 2),
            weekly     = 0.0,
        ))

    yhats = [p.yhat for p in points]
    direction = (
        "increasing" if slope > 0.01 else
        "decreasing" if slope < -0.01 else
        "stable"
    )

    return ProphetForecastResult(
        model_type          = "linear_trend",
        horizon_days        = horizon,
        confidence_interval = ci_width,
        points              = points,
        last_known_value    = round(balance, 2),
        last_known_date     = last_date,
        predicted_end       = round(yhats[-1], 2) if yhats else round(balance, 2),
        min_predicted       = round(min(yhats), 2) if yhats else round(balance, 2),
        max_predicted       = round(max(yhats), 2) if yhats else round(balance, 2),
        trend_direction     = direction,
        trend_slope         = round(slope, 4),
    )


def linear_forecast_spending(
    transactions: list[Transaction],
    horizon:      int   = 30,
    ci_width:     float = 0.80,
) -> SpendingForecastResult:
    """Linear regression on daily spending with prediction intervals."""
    data     = build_daily_series(transactions)
    spend_df = data.spend_df

    import math

    if spend_df.empty or len(spend_df) < 2:
        avg_daily = 0.0
        slope     = 0.0
        std_resid = 0.0
        start     = date.today()
        last_date = str(start - timedelta(days=1))
    else:
        x = np.arange(len(spend_df), dtype=float)
        y = spend_df["y"].values.astype(float)
        a, slope, std_resid = _linear_fit(x, y)
        avg_daily = float(y.mean())
        start     = spend_df["ds"].max().date() + timedelta(days=1)
        last_date = str(spend_df["ds"].max().date())

    z = math.sqrt(2) * _erfinv(ci_width)

    points: list[ForecastPoint] = []
    for i in range(horizon):
        day  = start + timedelta(days=i)
        yhat = max(0.0, avg_daily + slope * (i + 1))
        spread = std_resid * math.sqrt(i + 1) * z
        points.append(ForecastPoint(
            date       = str(day),
            yhat       = round(yhat, 2),
            yhat_lower = round(max(0.0, yhat - spread), 2),
            yhat_upper = round(yhat + spread, 2),
            trend      = round(yhat, 2),
            weekly     = 0.0,
        ))

    yhats      = [p.yhat for p in points]
    avg_fore   = sum(yhats) / len(yhats) if yhats else 0.0
    total_fore = sum(yhats)
    high_days  = [p.date for p in points if p.yhat > avg_fore * 1.5]
    low_days   = [p.date for p in points if 0 < p.yhat < avg_fore * 0.5]

    direction = (
        "increasing" if slope > 0.01 else
        "decreasing" if slope < -0.01 else
        "stable"
    )

    return SpendingForecastResult(
        model_type            = "linear_trend",
        horizon_days          = horizon,
        confidence_interval   = ci_width,
        points                = points,
        last_known_value      = round(avg_daily, 2),
        last_known_date       = last_date,
        predicted_end         = round(yhats[-1], 2) if yhats else 0.0,
        min_predicted         = round(min(yhats), 2) if yhats else 0.0,
        max_predicted         = round(max(yhats), 2) if yhats else 0.0,
        trend_direction       = direction,
        trend_slope           = round(slope, 4),
        avg_daily_forecast    = round(avg_fore, 2),
        total_forecast_spend  = round(total_fore, 2),
        high_spend_days       = high_days,
        low_spend_days        = low_days,
        weekly_pattern        = {},
    )


def _erfinv(p: float) -> float:
    """Approximation of inverse error function for CI z-score calculation."""
    import math
    # Beasley-Springer-Moro algorithm approximation
    p = max(0.001, min(0.999, p))
    if p < 0.5:
        sign = -1
        p_adj = p
    else:
        sign = 1
        p_adj = 1 - p

    t = math.sqrt(-2.0 * math.log(p_adj))
    c0, c1, c2 = 2.515517, 0.802853, 0.010328
    d1, d2, d3 = 1.432788, 0.189269, 0.001308
    z = t - (c0 + c1 * t + c2 * t**2) / (1 + d1 * t + d2 * t**2 + d3 * t**3)
    return sign * z / math.sqrt(2)
