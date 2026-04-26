"""
ml/forecasting/balance_predictor.py — Unified forecasting facade.

Public API (backward-compatible)
─────────────────────────────────
  predict_balance(transactions, horizon_days)
      → list[BalancePredictionPoint]      (legacy schema)

Rich API (new)
──────────────
  ForecastResult              — complete forecast with metadata + charts
  run_full_forecast(transactions, horizon, ci_width, currency)
      → ForecastResult
  forecast_spending(transactions, horizon, ci_width)
      → SpendingForecastResult
  forecast_balance(transactions, horizon, ci_width)
      → ProphetForecastResult

Selection strategy
──────────────────
  if Prophet available AND len(unique_days) >= 14:
      → Prophet (with fallback catch)
  else:
      → Linear OLS with prediction intervals

Chart payloads included in ForecastResult:
  balance_chart   — area chart: predicted balance + CI band
  spending_chart  — bar + CI chart: daily predicted spend
  trend_chart     — line chart comparing this month vs next month
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from models.transaction import Transaction, TransactionType
from models.schemas import BalancePredictionPoint
from ml.forecasting.feature_engineer import (
    build_daily_series, compute_training_stats, TrainingStats,
)
from ml.forecasting.prophet_model import (
    ProphetForecastResult, SpendingForecastResult,
    InsufficientDataError, ProphetUnavailableError,
    fit_and_forecast_balance, fit_and_forecast_spending,
    cross_validate_model,
)
from ml.forecasting.linear_fallback import (
    linear_forecast_balance, linear_forecast_spending,
)
from ml.forecasting.anomaly_detector import (
    detect_anomalies, detect_upcoming_risk, SpendingAnomaly, RiskDay,
)


# ── Full forecast result ──────────────────────────────────────────────────────

@dataclass
class ForecastResult:
    """Complete forecast package returned by run_full_forecast()."""

    # Model selection
    model_used:        str     # "prophet" | "linear_trend"
    model_version:     str     # e.g. "prophet-1.1.5"
    horizon_days:      int
    confidence_interval: float
    currency:          str

    # Training window summary
    training_stats:    TrainingStats

    # Balance forecast
    balance_forecast:  ProphetForecastResult

    # Spending forecast
    spending_forecast: SpendingForecastResult

    # Anomalies in historical data
    historical_anomalies: list[SpendingAnomaly]

    # Upcoming risk days
    risk_days:         list[RiskDay]

    # Accuracy metrics (populated if CV was run)
    accuracy:          Optional[dict] = None

    # Chart-ready JSON
    charts:            dict = field(default_factory=dict)

    # Metadata
    computed_at:       datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    warnings:          list[str] = field(default_factory=list)


# ── Public functions ──────────────────────────────────────────────────────────

def predict_balance(
    transactions: list[Transaction],
    horizon_days: int = 30,
) -> list[BalancePredictionPoint]:
    """
    Backward-compatible entry point — returns list[BalancePredictionPoint].
    Used by existing API routes and tests.
    """
    result = run_full_forecast(transactions, horizon=horizon_days)
    return [
        BalancePredictionPoint(
            date              = p.date,
            predicted_balance = p.yhat,
            lower_bound       = p.yhat_lower,
            upper_bound       = p.yhat_upper,
        )
        for p in result.balance_forecast.points
    ]


def forecast_balance(
    transactions: list[Transaction],
    horizon:      int   = 30,
    ci_width:     float = 0.80,
) -> ProphetForecastResult:
    """Balance forecast only (no spending model, no charts)."""
    data = build_daily_series(transactions)

    if _should_use_prophet(data):
        try:
            return fit_and_forecast_balance(data.balance_df, horizon, ci_width)
        except (InsufficientDataError, ProphetUnavailableError, Exception):
            pass

    return linear_forecast_balance(transactions, horizon, ci_width)


def forecast_spending(
    transactions: list[Transaction],
    horizon:      int   = 30,
    ci_width:     float = 0.80,
) -> SpendingForecastResult:
    """Spending forecast only (no balance model, no charts)."""
    data = build_daily_series(transactions)

    if _should_use_prophet(data):
        try:
            return fit_and_forecast_spending(data.spend_df, horizon, ci_width)
        except (InsufficientDataError, ProphetUnavailableError, Exception):
            pass

    return linear_forecast_spending(transactions, horizon, ci_width)


def run_full_forecast(
    transactions: list[Transaction],
    horizon:      int   = 30,
    ci_width:     float = 0.80,
    currency:     str   = "INR",
    run_cv:       bool  = False,
) -> ForecastResult:
    """
    Run both balance and spending forecasts, detect anomalies,
    and produce chart-ready JSON.

    Parameters
    ──────────
    transactions : all user transactions
    horizon      : forecast horizon in days
    ci_width     : confidence interval width (0.80 = 80%)
    currency     : display currency code
    run_cv       : whether to run expensive cross-validation (default False)
    """
    stats    = compute_training_stats(transactions)
    data     = build_daily_series(transactions)
    warnings: list[str] = []

    if stats.data_quality == "low":
        warnings.append(
            f"Only {stats.n_records} transactions available. "
            "Forecast accuracy will improve with more data."
        )

    # ── Select model ──────────────────────────────────────────────────────
    use_prophet = _should_use_prophet(data)
    model_used  = "prophet" if use_prophet else "linear_trend"
    model_ver   = _get_prophet_version()

    # ── Balance forecast ──────────────────────────────────────────────────
    bal_forecast: ProphetForecastResult
    if use_prophet:
        try:
            bal_forecast = fit_and_forecast_balance(data.balance_df, horizon, ci_width)
        except Exception as e:
            warnings.append(f"Prophet balance model failed ({e}), using linear fallback.")
            bal_forecast = linear_forecast_balance(transactions, horizon, ci_width)
            model_used   = "linear_trend"
    else:
        bal_forecast = linear_forecast_balance(transactions, horizon, ci_width)

    # ── Spending forecast ─────────────────────────────────────────────────
    sp_forecast: SpendingForecastResult
    if use_prophet and not data.spend_df.empty and len(data.spend_df) >= 14:
        try:
            sp_forecast = fit_and_forecast_spending(data.spend_df, horizon, ci_width)
        except Exception as e:
            warnings.append(f"Prophet spending model failed ({e}), using linear fallback.")
            sp_forecast = linear_forecast_spending(transactions, horizon, ci_width)
    else:
        sp_forecast = linear_forecast_spending(transactions, horizon, ci_width)

    # ── Anomaly detection ─────────────────────────────────────────────────
    daily_actuals = {
        str(row["ds"].date()): float(row["y"])
        for _, row in data.spend_df.iterrows()
    } if not data.spend_df.empty else {}

    anomalies = detect_anomalies(daily_actuals)
    risk_days = detect_upcoming_risk(sp_forecast.points, stats.avg_daily_spend)

    # ── Cross-validation ──────────────────────────────────────────────────
    accuracy = None
    if run_cv and use_prophet and not data.balance_df.empty:
        metrics  = cross_validate_model(data.balance_df, horizon, ci_width)
        if metrics.n_folds > 0:
            accuracy = {
                "mae":      metrics.mae,
                "rmse":     metrics.rmse,
                "mape_pct": metrics.mape,
                "coverage_pct": metrics.coverage,
                "n_folds":  metrics.n_folds,
            }

    # ── Charts ────────────────────────────────────────────────────────────
    charts = _build_charts(bal_forecast, sp_forecast, stats, risk_days)

    return ForecastResult(
        model_used           = model_used,
        model_version        = model_ver,
        horizon_days         = horizon,
        confidence_interval  = ci_width,
        currency             = currency,
        training_stats       = stats,
        balance_forecast     = bal_forecast,
        spending_forecast    = sp_forecast,
        historical_anomalies = anomalies,
        risk_days            = risk_days,
        accuracy             = accuracy,
        charts               = charts,
        computed_at          = datetime.now(timezone.utc),
        warnings             = warnings,
    )


# ── Private helpers ───────────────────────────────────────────────────────────

def _should_use_prophet(data) -> bool:
    """Return True if Prophet is installed and there's enough data."""
    if data.n_days < 14:
        return False
    try:
        import prophet  # noqa: F401
        return True
    except ImportError:
        return False


def _get_prophet_version() -> str:
    try:
        import prophet
        return f"prophet-{prophet.__version__}"
    except Exception:
        return "linear_trend-1.0"


def _build_charts(
    bal:    ProphetForecastResult,
    spend:  SpendingForecastResult,
    stats:  TrainingStats,
    risks:  list[RiskDay],
) -> dict:
    """Build chart-ready JSON payloads."""

    BALANCE_COLOUR  = "#22c55e"
    SPEND_COLOUR    = "#ef4444"
    CI_COLOUR       = "rgba(34,197,94,0.12)"
    RISK_COLOUR     = "#f97316"

    # ── Balance area chart ────────────────────────────────────────────────
    bal_labels = [p.date for p in bal.points]
    balance_chart = {
        "type":   "area",
        "labels": bal_labels,
        "datasets": [
            {
                "label":           "Predicted Balance",
                "data":            [p.yhat       for p in bal.points],
                "borderColor":     BALANCE_COLOUR,
                "backgroundColor": CI_COLOUR,
                "fill":            "+1",
                "tension":         0.4,
                "pointRadius":     2,
                "borderWidth":     2,
            },
            {
                "label":           "Upper Bound (80% CI)",
                "data":            [p.yhat_upper for p in bal.points],
                "borderColor":     "transparent",
                "backgroundColor": CI_COLOUR,
                "fill":            False,
                "pointRadius":     0,
            },
            {
                "label":           "Lower Bound (80% CI)",
                "data":            [p.yhat_lower for p in bal.points],
                "borderColor":     "transparent",
                "backgroundColor": CI_COLOUR,
                "fill":            False,
                "pointRadius":     0,
            },
        ],
        "annotations": {
            "zero_line": {"y": 0, "color": "#ef4444", "dash": [4, 4]},
            "current":   {"y": bal.last_known_value, "color": "#94a3b8", "dash": [6, 3]},
        },
        "meta": {
            "trend_direction": bal.trend_direction,
            "predicted_end":   bal.predicted_end,
            "min_predicted":   bal.min_predicted,
            "max_predicted":   bal.max_predicted,
            "last_known":      bal.last_known_value,
        },
    }

    # ── Daily spending bar chart ──────────────────────────────────────────
    risk_dates = {r.date for r in risks}
    spending_chart = {
        "type":   "bar",
        "labels": [p.date for p in spend.points],
        "datasets": [
            {
                "label": "Predicted Spend",
                "data":  [p.yhat for p in spend.points],
                "backgroundColor": [
                    RISK_COLOUR if p.date in risk_dates else SPEND_COLOUR + "99"
                    for p in spend.points
                ],
                "borderRadius": 3,
            },
            {
                "type":      "line",
                "label":     "Upper Bound",
                "data":      [p.yhat_upper for p in spend.points],
                "borderColor":     SPEND_COLOUR + "44",
                "backgroundColor": "transparent",
                "fill":            False,
                "pointRadius":     0,
                "borderDash":      [4, 4],
            },
        ],
        "avg_line":   spend.avg_daily_forecast,
        "risk_dates": list(risk_dates),
        "meta": {
            "avg_daily":   spend.avg_daily_forecast,
            "total_30d":   spend.total_forecast_spend,
            "high_days":   spend.high_spend_days[:5],
            "trend":       spend.trend_direction,
        },
    }

    # ── Weekly pattern radar ──────────────────────────────────────────────
    weekly_pattern_chart = {}
    if spend.weekly_pattern:
        DAY_ORDER = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        weekly_pattern_chart = {
            "type":   "radar",
            "labels": [d[:3] for d in DAY_ORDER],
            "datasets": [{
                "label":           "Avg Spend",
                "data":            [spend.weekly_pattern.get(d, 0.0) for d in DAY_ORDER],
                "backgroundColor": "rgba(239,68,68,0.15)",
                "borderColor":     SPEND_COLOUR,
                "borderWidth":     2,
                "pointRadius":     3,
            }],
        }

    # ── Summary KPI cards ─────────────────────────────────────────────────
    summary = {
        "current_balance":  bal.last_known_value,
        "predicted_balance_30d": bal.predicted_end,
        "change_30d":       round(bal.predicted_end - bal.last_known_value, 2),
        "change_pct":       round(
            (bal.predicted_end - bal.last_known_value) / max(abs(bal.last_known_value), 1) * 100, 1
        ),
        "avg_daily_spend":  spend.avg_daily_forecast,
        "total_forecast_spend": spend.total_forecast_spend,
        "trend_direction":  bal.trend_direction,
        "risk_days_count":  len(risks),
        "model_used":       bal.model_type,
    }

    return {
        "balance_chart":       balance_chart,
        "spending_chart":      spending_chart,
        "weekly_pattern_chart":weekly_pattern_chart,
        "summary":             summary,
    }
