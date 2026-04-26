"""
api/routes/predictions.py — ML forecasting endpoints.

Routes
──────
GET  /api/predictions/latest          Latest cached forecast (auto-runs if stale)
POST /api/predictions/run             Force-run a new forecast
GET  /api/predictions/spending        Spending-only forecast
GET  /api/predictions/balance         Balance-only forecast
GET  /api/predictions/charts          All chart payloads
GET  /api/predictions/charts/{name}   Single chart
GET  /api/predictions/anomalies       Historical spending anomalies
GET  /api/predictions/risk-days       Upcoming high-spend days
GET  /api/predictions/accuracy        Model accuracy (cross-validation)
GET  /api/predictions/                List all prediction runs
GET  /api/predictions/:id             Get specific prediction run
DELETE /api/predictions/:id           Delete prediction run
"""
from __future__ import annotations
import json
from dataclasses import asdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.middleware.auth import get_current_user
from db.session import get_db
from models.user import User
from models.transaction import Transaction
from models.prediction import Prediction, PredictionStatus, ModelType
from models.schemas import PredictionOut, MessageResponse
from ml.forecasting.balance_predictor import (
    predict_balance, run_full_forecast, forecast_balance,
    forecast_spending, ForecastResult,
)
from ml.forecasting.feature_engineer import compute_training_stats
from ml.forecasting.anomaly_detector import detect_anomalies
from ml.forecasting.prophet_model import cross_validate_model

router = APIRouter(prefix="/api/predictions", tags=["Predictions"])

CACHE_TTL_HOURS = 6
CHART_NAMES = ["balance_chart", "spending_chart", "weekly_pattern_chart", "summary"]


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _get_transactions(user_id: int, db: AsyncSession) -> list[Transaction]:
    result = await db.execute(
        select(Transaction).where(Transaction.user_id == user_id)
    )
    return result.scalars().all()


def _forecast_result_to_dict(result: ForecastResult) -> dict:
    """Serialise ForecastResult to a JSON-safe dict."""
    return {
        "model_used":         result.model_used,
        "model_version":      result.model_version,
        "horizon_days":       result.horizon_days,
        "confidence_interval":result.confidence_interval,
        "currency":           result.currency,
        "training_stats": {
            "n_records":       result.training_stats.n_records,
            "n_days":          result.training_stats.n_days,
            "calendar_days":   result.training_stats.calendar_days,
            "start_date":      result.training_stats.start_date,
            "end_date":        result.training_stats.end_date,
            "avg_daily_spend": result.training_stats.avg_daily_spend,
            "total_spend":     result.training_stats.total_spend,
            "total_income":    result.training_stats.total_income,
            "net":             result.training_stats.net,
            "current_balance": result.training_stats.current_balance,
            "data_quality":    result.training_stats.data_quality,
        },
        "balance_forecast": {
            "model_type":        result.balance_forecast.model_type,
            "last_known_value":  result.balance_forecast.last_known_value,
            "last_known_date":   result.balance_forecast.last_known_date,
            "predicted_end":     result.balance_forecast.predicted_end,
            "min_predicted":     result.balance_forecast.min_predicted,
            "max_predicted":     result.balance_forecast.max_predicted,
            "trend_direction":   result.balance_forecast.trend_direction,
            "trend_slope":       result.balance_forecast.trend_slope,
            "points": [
                {
                    "date":       p.date,
                    "predicted_balance": p.yhat,
                    "lower_bound":       p.yhat_lower,
                    "upper_bound":       p.yhat_upper,
                    "trend":             p.trend,
                }
                for p in result.balance_forecast.points
            ],
        },
        "spending_forecast": {
            "model_type":           result.spending_forecast.model_type,
            "avg_daily_forecast":   result.spending_forecast.avg_daily_forecast,
            "total_forecast_spend": result.spending_forecast.total_forecast_spend,
            "trend_direction":      result.spending_forecast.trend_direction,
            "high_spend_days":      result.spending_forecast.high_spend_days,
            "low_spend_days":       result.spending_forecast.low_spend_days,
            "weekly_pattern":       result.spending_forecast.weekly_pattern,
            "points": [
                {
                    "date":        p.date,
                    "predicted":   p.yhat,
                    "lower_bound": p.yhat_lower,
                    "upper_bound": p.yhat_upper,
                }
                for p in result.spending_forecast.points
            ],
        },
        "anomalies": [
            {
                "date":        a.date,
                "actual":      a.actual,
                "expected":    a.expected,
                "deviation":   a.deviation,
                "z_score":     a.z_score,
                "severity":    a.severity,
                "direction":   a.direction,
                "description": a.description,
            }
            for a in result.historical_anomalies
        ],
        "risk_days": [
            {
                "date":            r.date,
                "predicted":       r.predicted,
                "predicted_upper": r.predicted_upper,
                "risk_level":      r.risk_level,
                "reason":          r.reason,
            }
            for r in result.risk_days
        ],
        "accuracy":     result.accuracy,
        "charts":       result.charts,
        "computed_at":  result.computed_at.isoformat(),
        "warnings":     result.warnings,
    }


def _build_prediction_out(pred: Prediction) -> PredictionOut:
    out = PredictionOut.model_validate(pred)
    out.forecast_points = pred.get_forecast_points()
    return out


async def _get_pred_by_id(pred_id: int, user_id: int, db: AsyncSession) -> Prediction:
    result = await db.execute(
        select(Prediction).where(
            and_(Prediction.id == pred_id, Prediction.user_id == user_id)
        )
    )
    pred = result.scalar_one_or_none()
    if not pred:
        raise HTTPException(status_code=404, detail="Prediction not found.")
    return pred


async def _run_and_persist(
    user:         User,
    transactions: list[Transaction],
    horizon_days: int,
    db:           AsyncSession,
    run_cv:       bool = False,
) -> tuple[ForecastResult, Prediction]:
    """Run forecast, persist to DB, return (ForecastResult, Prediction)."""
    result = run_full_forecast(
        transactions = transactions,
        horizon      = horizon_days,
        ci_width     = 0.80,
        currency     = getattr(user, "currency", "INR"),
        run_cv       = run_cv,
    )

    stats    = result.training_stats
    bal_fore = result.balance_forecast
    sp_fore  = result.spending_forecast

    model_type = (
        ModelType.PROPHET if result.model_used == "prophet"
        else ModelType.LINEAR_TREND
    )

    pred = Prediction(
        user_id          = user.id,
        model_type       = model_type,
        horizon_days     = horizon_days,
        currency         = result.currency,
        training_records = stats.n_records,
        training_start   = datetime.fromisoformat(stats.start_date) if stats.start_date else None,
        training_end     = datetime.fromisoformat(stats.end_date)   if stats.end_date   else None,
        avg_daily_spend  = stats.avg_daily_spend,
        current_balance  = bal_fore.last_known_value,
        confidence_interval = result.confidence_interval,
        expires_at       = datetime.now(timezone.utc) + timedelta(hours=CACHE_TTL_HOURS),
    )

    # Store forecast points JSON
    points_dicts = [
        {
            "date":              p.date,
            "predicted_balance": p.yhat,
            "lower_bound":       p.yhat_lower,
            "upper_bound":       p.yhat_upper,
        }
        for p in bal_fore.points
    ]
    pred.set_forecast_points(points_dicts)
    pred.mark_complete()

    if result.accuracy:
        pred.mae  = result.accuracy.get("mae")
        pred.mape = result.accuracy.get("mape_pct")

    db.add(pred)
    await db.flush()

    return result, pred


# ════════════════════════════════════════════════════════════════════════════
# ROUTES
# ════════════════════════════════════════════════════════════════════════════

@router.get("/latest")
async def get_latest_prediction(
    horizon_days: int  = Query(30, ge=7, le=90),
    force_refresh:bool = Query(False, description="Bypass cache and run a fresh forecast"),
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Get the latest forecast, using the cache if it's still fresh.

    Returns a full ForecastResult including:
    - Balance forecast with 80% confidence intervals
    - Spending forecast with weekly pattern
    - Historical anomalies
    - Upcoming risk days
    - Chart-ready JSON payloads

    Runs a new forecast automatically if no valid cache exists or
    `force_refresh=true` is passed.
    """
    if not force_refresh:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=CACHE_TTL_HOURS)
        cache_result = await db.execute(
            select(Prediction).where(
                and_(
                    Prediction.user_id      == current_user.id,
                    Prediction.status       == PredictionStatus.COMPLETED,
                    Prediction.is_valid     == True,
                    Prediction.horizon_days == horizon_days,
                    Prediction.created_at   >= cutoff,
                )
            ).order_by(desc(Prediction.created_at)).limit(1)
        )
        cached = cache_result.scalar_one_or_none()
        if cached:
            # Re-run full forecast for charts/anomalies (cheap if Prophet not run)
            txns   = await _get_transactions(current_user.id, db)
            result = run_full_forecast(txns, horizon=horizon_days,
                                       currency=getattr(current_user, "currency", "INR"))
            data   = _forecast_result_to_dict(result)
            data["from_cache"]  = True
            data["cached_pred_id"] = cached.id
            return data

    txns        = await _get_transactions(current_user.id, db)
    result, _   = await _run_and_persist(current_user, txns, horizon_days, db)
    data        = _forecast_result_to_dict(result)
    data["from_cache"] = False
    return data


@router.post("/run", status_code=status.HTTP_201_CREATED)
async def run_prediction(
    horizon_days: int  = Query(30, ge=7, le=90),
    run_cv:       bool = Query(False, description="Run cross-validation to compute accuracy metrics"),
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Force-run a new forecast, ignoring any cached results.
    Optionally run cross-validation for accuracy metrics (slower, ~5–15 seconds).
    """
    txns        = await _get_transactions(current_user.id, db)
    result, pred = await _run_and_persist(current_user, txns, horizon_days, db, run_cv)
    data         = _forecast_result_to_dict(result)
    data["prediction_id"] = pred.id
    return data


@router.get("/spending")
async def get_spending_forecast(
    horizon_days: int  = Query(30, ge=7, le=90),
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Spending-only forecast (no balance).
    Returns daily predicted spend with upper/lower bounds,
    weekly pattern, and high/low spend day identification.
    """
    txns   = await _get_transactions(current_user.id, db)
    result = forecast_spending(txns, horizon=horizon_days)

    return {
        "model_type":           result.model_type,
        "horizon_days":         horizon_days,
        "avg_daily_forecast":   result.avg_daily_forecast,
        "total_forecast_spend": result.total_forecast_spend,
        "trend_direction":      result.trend_direction,
        "trend_slope":          result.trend_slope,
        "high_spend_days":      result.high_spend_days,
        "low_spend_days":       result.low_spend_days,
        "weekly_pattern":       result.weekly_pattern,
        "points": [
            {
                "date":        p.date,
                "predicted":   p.yhat,
                "lower_bound": p.yhat_lower,
                "upper_bound": p.yhat_upper,
            }
            for p in result.points
        ],
    }


@router.get("/balance")
async def get_balance_forecast(
    horizon_days: int  = Query(30, ge=7, le=90),
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Balance-only forecast.
    Returns predicted account balance with confidence intervals.
    """
    txns   = await _get_transactions(current_user.id, db)
    result = forecast_balance(txns, horizon=horizon_days)

    return {
        "model_type":       result.model_type,
        "horizon_days":     horizon_days,
        "last_known_value": result.last_known_value,
        "last_known_date":  result.last_known_date,
        "predicted_end":    result.predicted_end,
        "min_predicted":    result.min_predicted,
        "max_predicted":    result.max_predicted,
        "trend_direction":  result.trend_direction,
        "trend_slope":      result.trend_slope,
        "points": [
            {
                "date":              p.date,
                "predicted_balance": p.yhat,
                "lower_bound":       p.yhat_lower,
                "upper_bound":       p.yhat_upper,
            }
            for p in result.points
        ],
    }


@router.get("/charts")
async def get_all_charts(
    horizon_days: int = Query(30, ge=7, le=90),
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    All chart payloads for the forecast dashboard tab.

    Available charts:
    - `balance_chart`        — area chart with CI band
    - `spending_chart`       — bar chart with risk day highlights
    - `weekly_pattern_chart` — radar chart of day-of-week spending pattern
    - `summary`              — KPI summary cards data
    """
    txns   = await _get_transactions(current_user.id, db)
    result = run_full_forecast(txns, horizon=horizon_days,
                               currency=getattr(current_user, "currency", "INR"))
    return result.charts


@router.get("/charts/{chart_name}")
async def get_single_chart(
    chart_name:   str,
    horizon_days: int = Query(30, ge=7, le=90),
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Single forecast chart by name."""
    if chart_name not in CHART_NAMES:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown chart: {chart_name!r}. Available: {CHART_NAMES}",
        )
    txns   = await _get_transactions(current_user.id, db)
    result = run_full_forecast(txns, horizon=horizon_days,
                               currency=getattr(current_user, "currency", "INR"))
    chart  = result.charts.get(chart_name)
    if chart is None:
        raise HTTPException(status_code=404, detail=f"Chart {chart_name!r} not found.")
    return {chart_name: chart}


@router.get("/anomalies")
async def get_anomalies(
    threshold_z:  float = Query(2.0, ge=1.0, le=4.0,
                               description="Z-score threshold (lower = more sensitive)"),
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Detect historical spending anomalies using Z-score analysis.

    Returns days where actual spending deviated significantly from
    the rolling 14-day mean. Useful for identifying one-time big
    purchases, unusual refund spikes, or forgotten subscriptions.
    """
    txns   = await _get_transactions(current_user.id, db)
    result = run_full_forecast(txns, currency=getattr(current_user, "currency", "INR"))

    # Re-compute with custom threshold
    from ml.forecasting.feature_engineer import build_daily_series
    data = build_daily_series(txns)
    daily_actuals = {
        str(row["ds"].date()): float(row["y"])
        for _, row in data.spend_df.iterrows()
    } if not data.spend_df.empty else {}

    anomalies = detect_anomalies(daily_actuals, threshold_z=threshold_z)

    return {
        "anomalies": [
            {
                "date":        a.date,
                "actual":      a.actual,
                "expected":    a.expected,
                "deviation":   a.deviation,
                "z_score":     a.z_score,
                "severity":    a.severity,
                "direction":   a.direction,
                "description": a.description,
            }
            for a in anomalies
        ],
        "total":       len(anomalies),
        "threshold_z": threshold_z,
    }


@router.get("/risk-days")
async def get_risk_days(
    horizon_days: int = Query(30, ge=7, le=90),
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Upcoming days with elevated spending risk.
    Flags days where the predicted spend is significantly above average.
    """
    txns   = await _get_transactions(current_user.id, db)
    result = run_full_forecast(txns, horizon=horizon_days,
                               currency=getattr(current_user, "currency", "INR"))
    return {
        "risk_days": [
            {
                "date":            r.date,
                "predicted":       r.predicted,
                "predicted_upper": r.predicted_upper,
                "risk_level":      r.risk_level,
                "reason":          r.reason,
            }
            for r in result.risk_days
        ],
        "total":       len(result.risk_days),
        "avg_daily":   result.spending_forecast.avg_daily_forecast,
    }


@router.get("/accuracy")
async def get_model_accuracy(
    horizon_days: int = Query(30, ge=7, le=60),
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Run Prophet cross-validation to compute accuracy metrics.

    Returns MAE, RMSE, MAPE, and CI coverage.
    This endpoint is slower (~5–15 seconds for large datasets).
    Only available when Prophet is installed and enough data exists.
    """
    txns  = await _get_transactions(current_user.id, db)
    stats = compute_training_stats(txns)

    if stats.n_days < horizon_days * 2:
        return {
            "available": False,
            "reason":    f"Need at least {horizon_days * 2} days of data. Have {stats.n_days}.",
            "metrics":   None,
        }

    result = run_full_forecast(txns, horizon=horizon_days, run_cv=True,
                               currency=getattr(current_user, "currency", "INR"))

    return {
        "available": result.accuracy is not None,
        "model_used": result.model_used,
        "metrics":   result.accuracy,
        "training":  {
            "n_records":  stats.n_records,
            "n_days":     stats.n_days,
            "data_quality": stats.data_quality,
        },
    }


# ── Persisted prediction CRUD ──────────────────────────────────────────────────

@router.get("/")
async def list_predictions(
    limit:        int = Query(10, ge=1, le=50),
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """List historical prediction runs for the current user."""
    result = await db.execute(
        select(Prediction)
        .where(Prediction.user_id == current_user.id)
        .order_by(desc(Prediction.created_at))
        .limit(limit)
    )
    preds = result.scalars().all()
    return [_build_prediction_out(p) for p in preds]


@router.get("/{pred_id}")
async def get_prediction(
    pred_id:      int,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Retrieve a specific prediction run with full forecast points."""
    pred = await _get_pred_by_id(pred_id, current_user.id, db)
    return _build_prediction_out(pred)


@router.delete("/{pred_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_prediction(
    pred_id:      int,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Delete a prediction run from the database."""
    pred = await _get_pred_by_id(pred_id, current_user.id, db)
    await db.delete(pred)

from __future__ import annotations
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.middleware.auth import get_current_user
from db.session import get_db
from models.user import User
from models.transaction import Transaction
from models.prediction import Prediction, PredictionStatus, ModelType
from models.schemas import PredictionOut, MessageResponse
from ml.forecasting.balance_predictor import predict_balance

router = APIRouter(prefix="/api/predictions", tags=["Predictions"])

# Cache TTL: re-use an existing prediction unless data is this old
CACHE_TTL_HOURS = 6


# ── Helpers ───────────────────────────────────────────────────────────────────

def _build_prediction_out(pred: Prediction) -> PredictionOut:
    """Convert ORM model → Pydantic schema, injecting parsed forecast points."""
    out = PredictionOut.model_validate(pred)
    out.forecast_points = pred.get_forecast_points()
    return out


async def _get_prediction(pred_id: int, user_id: int, db: AsyncSession) -> Prediction:
    result = await db.execute(
        select(Prediction).where(
            and_(Prediction.id == pred_id, Prediction.user_id == user_id)
        )
    )
    pred = result.scalar_one_or_none()
    if not pred:
        raise HTTPException(status_code=404, detail="Prediction not found.")
    return pred


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get("/latest", response_model=PredictionOut)
async def get_latest_prediction(
    horizon_days: int = Query(30, ge=7, le=90),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Return the most recent valid prediction.
    If none exists or the cached one is older than CACHE_TTL_HOURS, run a new one.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(hours=CACHE_TTL_HOURS)

    result = await db.execute(
        select(Prediction).where(
            and_(
                Prediction.user_id     == current_user.id,
                Prediction.status      == PredictionStatus.COMPLETED,
                Prediction.is_valid    == True,
                Prediction.horizon_days == horizon_days,
                Prediction.created_at  >= cutoff,
            )
        ).order_by(desc(Prediction.created_at)).limit(1)
    )
    pred = result.scalar_one_or_none()

    if pred:
        return _build_prediction_out(pred)

    # No fresh cache — run a new forecast inline
    return await _run_forecast(current_user, horizon_days, db)


@router.post("/run", response_model=PredictionOut, status_code=status.HTTP_201_CREATED)
async def run_prediction(
    horizon_days: int = Query(30, ge=7, le=90),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Force-run a new balance forecast regardless of cache state."""
    return await _run_forecast(current_user, horizon_days, db)


@router.get("/", response_model=list[PredictionOut])
async def list_predictions(
    limit: int = Query(10, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List historical prediction runs for the current user."""
    result = await db.execute(
        select(Prediction)
        .where(Prediction.user_id == current_user.id)
        .order_by(desc(Prediction.created_at))
        .limit(limit)
    )
    preds = result.scalars().all()
    return [_build_prediction_out(p) for p in preds]


@router.get("/{pred_id}", response_model=PredictionOut)
async def get_prediction(
    pred_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve a specific prediction run with full forecast data."""
    pred = await _get_prediction(pred_id, current_user.id, db)
    return _build_prediction_out(pred)


@router.delete("/{pred_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_prediction(
    pred_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete a prediction run."""
    pred = await _get_prediction(pred_id, current_user.id, db)
    await db.delete(pred)


# ── Internal forecast runner ──────────────────────────────────────────────────

async def _run_forecast(
    user: User, horizon_days: int, db: AsyncSession
) -> PredictionOut:
    """
    Fetch user transactions, run Prophet/linear model, persist result,
    return PredictionOut.
    """
    txn_result = await db.execute(
        select(Transaction).where(Transaction.user_id == user.id)
    )
    transactions = txn_result.scalars().all()

    # Determine model type
    model_type = (
        ModelType.PROPHET if len(transactions) >= 14 else ModelType.LINEAR_TREND
    )

    # Build the Prediction record (start as PENDING)
    from models.transaction import TransactionType
    debits = [t for t in transactions if t.transaction_type == TransactionType.DEBIT]
    avg_daily = (
        sum(t.amount for t in debits) / max(1, len(debits)) if debits else 0.0
    )
    training_start = min((t.date for t in transactions), default=None)
    training_end   = max((t.date for t in transactions), default=None)

    pred = Prediction(
        user_id          = user.id,
        model_type       = model_type,
        horizon_days     = horizon_days,
        currency         = user.currency,
        training_records = len(transactions),
        training_start   = training_start,
        training_end     = training_end,
        avg_daily_spend  = round(avg_daily, 2),
        expires_at       = datetime.now(timezone.utc) + timedelta(hours=CACHE_TTL_HOURS),
    )
    db.add(pred)
    await db.flush()   # get pred.id

    try:
        points = predict_balance(transactions, horizon_days=horizon_days)
        point_dicts = [p.model_dump() for p in points]
        pred.set_forecast_points(point_dicts)
        pred.mark_complete()
    except Exception as exc:
        pred.mark_failed(str(exc))

    await db.flush()
    return _build_prediction_out(pred)
