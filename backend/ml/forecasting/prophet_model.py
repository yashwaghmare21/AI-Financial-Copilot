"""
ml/forecasting/prophet_model.py

Two Prophet models per user:
  1. SpendingModel  — forecasts daily debit spend
  2. BalanceModel   — forecasts cumulative account balance

Both models:
  - Auto-configure seasonality based on data length
  - Return forecast + confidence intervals
  - Expose evaluation metrics (MAE, MAPE, RMSE) via cross-validation
  - Handle cold-start gracefully (< 14 days → raise InsufficientDataError)

Exported
────────
  ProphetForecastResult   (dataclass)
  SpendingForecastResult  (dataclass, extends with spend-specific fields)
  fit_and_forecast_balance(df, horizon, ci_width) → ProphetForecastResult
  fit_and_forecast_spending(df, horizon, ci_width) → SpendingForecastResult
  cross_validate_model(df, horizon)               → ModelMetrics
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import pandas as pd
import numpy as np


# ── Custom exceptions ─────────────────────────────────────────────────────────

class InsufficientDataError(Exception):
    """Raised when there are not enough data points to fit Prophet."""
    def __init__(self, n_records: int, required: int = 14):
        self.n_records = n_records
        self.required  = required
        super().__init__(
            f"Prophet requires at least {required} daily data points. "
            f"Got {n_records}. Use linear fallback instead."
        )


class ProphetUnavailableError(Exception):
    """Raised when the prophet package is not installed."""
    pass


# ── Result data classes ───────────────────────────────────────────────────────

@dataclass
class ForecastPoint:
    date:       str     # ISO date string
    yhat:       float   # central forecast value
    yhat_lower: float   # lower confidence bound
    yhat_upper: float   # upper confidence bound
    trend:      float   # trend component only
    weekly:     float   # weekly seasonality component


@dataclass
class ProphetForecastResult:
    model_type:        str     # "prophet_balance" | "prophet_spending"
    horizon_days:      int
    confidence_interval: float
    points:            list[ForecastPoint]
    # Last known value (used to anchor predictions)
    last_known_value:  float
    last_known_date:   str
    # Summary
    predicted_end:     float
    min_predicted:     float
    max_predicted:     float
    # Trend direction
    trend_direction:   str     # "increasing" | "decreasing" | "stable"
    trend_slope:       float   # avg change per day


@dataclass
class SpendingForecastResult(ProphetForecastResult):
    # Spending-specific
    avg_daily_forecast:    float = 0.0
    total_forecast_spend:  float = 0.0
    high_spend_days:       list[str] = field(default_factory=list)  # days > avg * 1.5
    low_spend_days:        list[str] = field(default_factory=list)  # days < avg * 0.5
    weekly_pattern:        dict[str, float] = field(default_factory=dict)  # Mon–Sun avg


@dataclass
class ModelMetrics:
    mae:    float   # Mean Absolute Error
    rmse:   float   # Root Mean Square Error
    mape:   float   # Mean Absolute Percentage Error (%)
    coverage: float # % of actuals within the CI bounds
    n_folds:  int


# ── Prophet factory ───────────────────────────────────────────────────────────

def _get_prophet():
    """Import Prophet lazily — raises ProphetUnavailableError if not installed."""
    try:
        from prophet import Prophet
        return Prophet
    except ImportError:
        raise ProphetUnavailableError(
            "Prophet is not installed. Run: pip install prophet"
        )


def _build_model(
    df:                 pd.DataFrame,
    ci_width:           float = 0.80,
    weekly_seasonality: bool  = True,
    changepoint_scale:  float = 0.05,
) -> "Prophet":  # type: ignore
    Prophet = _get_prophet()
    n = len(df)
    return Prophet(
        interval_width         = ci_width,
        changepoint_prior_scale= changepoint_scale,
        yearly_seasonality     = n >= 365,
        weekly_seasonality     = weekly_seasonality and n >= 14,
        daily_seasonality      = False,
        uncertainty_samples    = 500,
    )


def _trend_direction(points: list[ForecastPoint]) -> tuple[str, float]:
    """Compute overall trend direction and daily slope from forecast points."""
    if len(points) < 2:
        return "stable", 0.0
    first = points[0].yhat
    last  = points[-1].yhat
    n     = len(points)
    slope = (last - first) / n

    if abs(slope) < 0.01 * abs(first + 1):
        direction = "stable"
    elif slope > 0:
        direction = "increasing"
    else:
        direction = "decreasing"

    return direction, round(slope, 4)


# ── Balance forecaster ────────────────────────────────────────────────────────

def fit_and_forecast_balance(
    df:           pd.DataFrame,   # {ds: datetime, y: cumulative balance}
    horizon:      int   = 30,
    ci_width:     float = 0.80,
) -> ProphetForecastResult:
    """
    Fit Prophet on the cumulative balance series and return a forecast.

    Parameters
    ──────────
    df       : Prophet-format DataFrame with ds and y columns (y = cum balance)
    horizon  : forecast horizon in days
    ci_width : confidence interval width (0.80 = 80% CI)
    """
    if len(df) < 14:
        raise InsufficientDataError(len(df))

    model = _build_model(df, ci_width, weekly_seasonality=True)

    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model.fit(df)

    future   = model.make_future_dataframe(periods=horizon, freq="D")
    forecast = model.predict(future)

    # Extract only future rows
    last_ds   = df["ds"].max()
    fut_rows  = forecast[forecast["ds"] > last_ds].head(horizon)

    last_y    = float(df.loc[df["ds"] == last_ds, "y"].values[0])
    last_date = str(last_ds.date())

    points = [
        ForecastPoint(
            date       = str(row["ds"].date()),
            yhat       = round(float(row["yhat"]), 2),
            yhat_lower = round(float(row["yhat_lower"]), 2),
            yhat_upper = round(float(row["yhat_upper"]), 2),
            trend      = round(float(row["trend"]), 2),
            weekly     = round(float(row.get("weekly", 0)), 4),
        )
        for _, row in fut_rows.iterrows()
    ]

    direction, slope = _trend_direction(points)
    yhats = [p.yhat for p in points]

    return ProphetForecastResult(
        model_type         = "prophet_balance",
        horizon_days       = horizon,
        confidence_interval= ci_width,
        points             = points,
        last_known_value   = round(last_y, 2),
        last_known_date    = last_date,
        predicted_end      = round(yhats[-1], 2) if yhats else round(last_y, 2),
        min_predicted      = round(min(yhats), 2) if yhats else round(last_y, 2),
        max_predicted      = round(max(yhats), 2) if yhats else round(last_y, 2),
        trend_direction    = direction,
        trend_slope        = slope,
    )


# ── Spending forecaster ───────────────────────────────────────────────────────

def fit_and_forecast_spending(
    df:           pd.DataFrame,   # {ds: datetime, y: daily spend (non-negative)}
    horizon:      int   = 30,
    ci_width:     float = 0.80,
) -> SpendingForecastResult:
    """
    Fit Prophet on daily spending and return a spending forecast with
    weekly pattern extraction and high/low spend day identification.
    """
    if len(df) < 14:
        raise InsufficientDataError(len(df))

    # Spending is always non-negative — clip and log-transform to stabilise
    df = df.copy()
    df["y"] = df["y"].clip(lower=0)

    # Use a higher changepoint scale for spending (more reactive to change)
    model = _build_model(df, ci_width, weekly_seasonality=True, changepoint_scale=0.10)

    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model.fit(df)

    future   = model.make_future_dataframe(periods=horizon, freq="D")
    forecast = model.predict(future)

    last_ds   = df["ds"].max()
    fut_rows  = forecast[forecast["ds"] > last_ds].head(horizon)
    last_date = str(last_ds.date())

    points = [
        ForecastPoint(
            date       = str(row["ds"].date()),
            yhat       = round(max(0.0, float(row["yhat"])), 2),
            yhat_lower = round(max(0.0, float(row["yhat_lower"])), 2),
            yhat_upper = round(max(0.0, float(row["yhat_upper"])), 2),
            trend      = round(float(row["trend"]), 2),
            weekly     = round(float(row.get("weekly", 0)), 4),
        )
        for _, row in fut_rows.iterrows()
    ]

    yhats      = [p.yhat for p in points]
    avg_daily  = sum(yhats) / len(yhats) if yhats else 0.0
    total_fore = sum(yhats)

    # High / low spend days
    high_days = [p.date for p in points if p.yhat > avg_daily * 1.5]
    low_days  = [p.date for p in points if p.yhat < avg_daily * 0.5 and p.yhat > 0]

    # Weekly pattern from historical data
    weekly_pat: dict[str, float] = {}
    if "weekly" in forecast.columns:
        DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        hist = forecast[forecast["ds"] <= last_ds].copy()
        hist["dow"] = hist["ds"].dt.dayofweek
        for dow, name in enumerate(DAYS):
            vals = hist.loc[hist["dow"] == dow, "weekly"]
            weekly_pat[name] = round(float(vals.mean()), 2) if len(vals) else 0.0

    direction, slope = _trend_direction(points)

    return SpendingForecastResult(
        model_type            = "prophet_spending",
        horizon_days          = horizon,
        confidence_interval   = ci_width,
        points                = points,
        last_known_value      = round(float(df["y"].iloc[-1]), 2),
        last_known_date       = last_date,
        predicted_end         = round(yhats[-1], 2) if yhats else 0.0,
        min_predicted         = round(min(yhats), 2) if yhats else 0.0,
        max_predicted         = round(max(yhats), 2) if yhats else 0.0,
        trend_direction       = direction,
        trend_slope           = slope,
        avg_daily_forecast    = round(avg_daily, 2),
        total_forecast_spend  = round(total_fore, 2),
        high_spend_days       = high_days,
        low_spend_days        = low_days,
        weekly_pattern        = weekly_pat,
    )


# ── Cross-validation metrics ──────────────────────────────────────────────────

def cross_validate_model(
    df:           pd.DataFrame,
    horizon:      int   = 30,
    ci_width:     float = 0.80,
    n_folds:      int   = 3,
) -> ModelMetrics:
    """
    Evaluate model accuracy using Prophet's built-in cross-validation.
    Uses a rolling forecast window to estimate MAE, RMSE, MAPE.
    """
    if len(df) < horizon * 2:
        # Not enough data for meaningful CV — return empty metrics
        return ModelMetrics(mae=0.0, rmse=0.0, mape=0.0, coverage=0.0, n_folds=0)

    try:
        from prophet.diagnostics import cross_validation, performance_metrics

        model = _build_model(df, ci_width)
        with __import__("warnings").catch_warnings():
            __import__("warnings").simplefilter("ignore")
            model.fit(df)

        horizon_str = f"{horizon} days"
        period_str  = f"{max(7, horizon // n_folds)} days"
        initial_str = f"{max(30, len(df) - horizon * n_folds)} days"

        cv_df      = cross_validation(model, horizon=horizon_str,
                                      period=period_str, initial=initial_str,
                                      parallel=None)
        perf       = performance_metrics(cv_df, rolling_window=1)

        mae  = round(float(perf["mae"].mean()),   2)
        rmse = round(float(perf["rmse"].mean()),  2)
        mape = round(float(perf["mape"].mean()) * 100, 2)

        # Coverage: % of actuals within CI
        coverage = round(
            float(((cv_df["y"] >= cv_df["yhat_lower"]) &
                   (cv_df["y"] <= cv_df["yhat_upper"])).mean()) * 100, 1
        )

        return ModelMetrics(mae=mae, rmse=rmse, mape=mape,
                            coverage=coverage, n_folds=n_folds)

    except Exception:
        return ModelMetrics(mae=0.0, rmse=0.0, mape=0.0, coverage=0.0, n_folds=0)
