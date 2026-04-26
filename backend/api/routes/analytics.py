"""
api/routes/analytics.py — Analytics API with date filtering and chart-ready JSON.

Routes
──────
GET /api/analytics/summary           Full analytics result (all widgets)
GET /api/analytics/kpi               Lightweight KPI-only summary
GET /api/analytics/categories        Category spending breakdown
GET /api/analytics/monthly           Monthly trends (income, spending, net)
GET /api/analytics/weekly            Weekly spending aggregates
GET /api/analytics/merchants         Top merchants by spend
GET /api/analytics/charts/{name}     Single chart payload
GET /api/analytics/charts            All chart payloads
GET /api/analytics/comparison        Period-over-period comparison
GET /api/analytics/patterns          Behavioural patterns (DoW, HoD, streaks)
GET /api/analytics/daily             Daily spending totals (heatmap data)
GET /api/analytics/health-score      Financial health score
GET /api/analytics/insights          Natural-language insights
GET /api/analytics/predictions       Balance forecast
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.middleware.auth import get_current_user
from db.session import get_db
from models.user import User
from models.transaction import Transaction
from models.schemas import AnalyticsSummary, HealthScoreResponse
from services.analytics import compute_analytics
from services.analytics_engine import AnalyticsEngine
from services.health_score import compute_health_score
from services.insights import generate_insights
from ml.forecasting.balance_predictor import predict_balance

router = APIRouter(prefix="/api/analytics", tags=["Analytics"])

# ── Shared date-range query params ────────────────────────────────────────────

DateFrom = Annotated[
    Optional[datetime],
    Query(description="Filter from this date (ISO 8601). Default: 90 days ago."),
]
DateTo = Annotated[
    Optional[datetime],
    Query(description="Filter to this date (ISO 8601). Default: now."),
]


def _default_range() -> tuple[datetime, datetime]:
    now   = datetime.now(timezone.utc)
    start = now - timedelta(days=90)
    return start, now


async def _get_transactions(user_id: int, db: AsyncSession) -> list[Transaction]:
    result = await db.execute(
        select(Transaction).where(Transaction.user_id == user_id)
    )
    return result.scalars().all()


def _make_engine(
    transactions: list[Transaction],
    user: User,
) -> AnalyticsEngine:
    return AnalyticsEngine(
        transactions   = transactions,
        monthly_income = user.monthly_income,
        currency       = getattr(user, "currency", "INR"),
    )


# ════════════════════════════════════════════════════════════════════════════
# FULL SUMMARY
# ════════════════════════════════════════════════════════════════════════════

@router.get("/summary")
async def get_summary(
    date_from:      DateFrom = None,
    date_to:        DateTo   = None,
    top_merchants:  int      = Query(10, ge=1, le=50),
    include_charts: bool     = Query(True,  description="Include chart-ready JSON payloads"),
    include_comparison: bool = Query(True,  description="Include period-over-period comparison"),
    current_user:   User         = Depends(get_current_user),
    db:             AsyncSession = Depends(get_db),
):
    """
    Full analytics payload for the main dashboard.

    Returns all data needed to render every dashboard widget in a single
    request: KPIs, category breakdown, monthly trends, merchant stats,
    daily data, behavioural patterns, all chart payloads, and a comparison
    against the equivalent previous period.
    """
    txns   = await _get_transactions(current_user.id, db)
    engine = _make_engine(txns, current_user)
    return engine.compute(
        date_from           = date_from,
        date_to             = date_to,
        top_merchants       = top_merchants,
        include_charts      = include_charts,
        include_comparison  = include_comparison,
    )


# ════════════════════════════════════════════════════════════════════════════
# KPI SUMMARY (lightweight)
# ════════════════════════════════════════════════════════════════════════════

@router.get("/kpi")
async def get_kpi(
    date_from:    DateFrom = None,
    date_to:      DateTo   = None,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Lightweight KPI summary — fast response with no chart JSON or comparison.
    Ideal for header cards that refresh frequently.
    """
    txns   = await _get_transactions(current_user.id, db)
    engine = _make_engine(txns, current_user)
    return engine.kpi_summary(date_from, date_to)


# ════════════════════════════════════════════════════════════════════════════
# CATEGORY BREAKDOWN
# ════════════════════════════════════════════════════════════════════════════

@router.get("/categories")
async def get_categories(
    date_from:    DateFrom = None,
    date_to:      DateTo   = None,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Spending broken down by category.

    Each entry includes:
    - `total`      — total amount spent (debits only)
    - `count`      — number of transactions
    - `avg`        — average transaction amount
    - `min` / `max`— range of amounts
    - `percentage` — share of total spend

    Sorted by total spend descending.
    """
    txns   = await _get_transactions(current_user.id, db)
    engine = _make_engine(txns, current_user)
    return {"categories": engine.category_breakdown(date_from, date_to)}


# ════════════════════════════════════════════════════════════════════════════
# MONTHLY TRENDS
# ════════════════════════════════════════════════════════════════════════════

@router.get("/monthly")
async def get_monthly(
    date_from:    DateFrom = None,
    date_to:      DateTo   = None,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Monthly income vs. spending breakdown with per-month category splits.

    Each entry includes:
    - `month` / `label`     — period identifier ("2024-01" / "Jan 2024")
    - `total_spent`         — total debits
    - `total_income`        — total credits
    - `net`                 — income − spending
    - `savings_rate`        — percentage of income saved
    - `category_split`      — {category: amount} for stacked bar chart
    """
    txns   = await _get_transactions(current_user.id, db)
    engine = _make_engine(txns, current_user)
    full   = engine.compute(date_from, date_to, include_charts=False, include_comparison=False)
    return {"monthly": full["monthly"]}


# ════════════════════════════════════════════════════════════════════════════
# WEEKLY TRENDS
# ════════════════════════════════════════════════════════════════════════════

@router.get("/weekly")
async def get_weekly(
    date_from:    DateFrom = None,
    date_to:      DateTo   = None,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Weekly spending aggregates (ISO week, Monday-anchored)."""
    txns   = await _get_transactions(current_user.id, db)
    engine = _make_engine(txns, current_user)
    full   = engine.compute(date_from, date_to, include_charts=False, include_comparison=False)
    return {"weekly": full["weekly"]}


# ════════════════════════════════════════════════════════════════════════════
# TOP MERCHANTS
# ════════════════════════════════════════════════════════════════════════════

@router.get("/merchants")
async def get_merchants(
    date_from:    DateFrom = None,
    date_to:      DateTo   = None,
    top_n:        int      = Query(10, ge=1, le=50),
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Top merchants by total spend.

    Each entry includes total amount, transaction count, average amount,
    first/last seen dates, and associated spending categories.
    """
    txns   = await _get_transactions(current_user.id, db)
    engine = _make_engine(txns, current_user)
    return {"merchants": engine.top_merchants(date_from, date_to, top_n=top_n)}


# ════════════════════════════════════════════════════════════════════════════
# DAILY SPENDING
# ════════════════════════════════════════════════════════════════════════════

@router.get("/daily")
async def get_daily(
    date_from:    DateFrom = None,
    date_to:      DateTo   = None,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Daily debit totals as {YYYY-MM-DD: amount}.
    Used for the calendar heatmap widget.
    """
    txns   = await _get_transactions(current_user.id, db)
    engine = _make_engine(txns, current_user)
    full   = engine.compute(date_from, date_to, include_charts=False, include_comparison=False)
    return {"daily": full["daily"]}


# ════════════════════════════════════════════════════════════════════════════
# BEHAVIOURAL PATTERNS
# ════════════════════════════════════════════════════════════════════════════

@router.get("/patterns")
async def get_patterns(
    date_from:    DateFrom = None,
    date_to:      DateTo   = None,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Spending behaviour patterns:
    - `day_of_week`  — average spend per day (Mon–Sun)
    - `hour_of_day`  — total spend per hour (0–23)
    - `streak`       — current and longest spending-free streak
    """
    txns   = await _get_transactions(current_user.id, db)
    engine = _make_engine(txns, current_user)
    full   = engine.compute(date_from, date_to, include_charts=False, include_comparison=False)
    return full["patterns"]


# ════════════════════════════════════════════════════════════════════════════
# CHARTS
# ════════════════════════════════════════════════════════════════════════════

CHART_NAMES = [
    "category_pie", "category_bar", "monthly_trend", "monthly_stacked",
    "weekly_sparkline", "merchant_bar", "day_of_week",
    "daily_heatmap", "cashflow", "savings_gauge",
]


@router.get("/charts")
async def get_all_charts(
    date_from:    DateFrom = None,
    date_to:      DateTo   = None,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    All chart payloads in a single request.
    Returns a dict keyed by chart name, each value ready for direct use
    with Recharts or Chart.js.
    """
    txns   = await _get_transactions(current_user.id, db)
    engine = _make_engine(txns, current_user)
    return engine.chart_data(date_from, date_to)


@router.get("/charts/{chart_name}")
async def get_single_chart(
    chart_name:   str,
    date_from:    DateFrom = None,
    date_to:      DateTo   = None,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    A single chart payload by name.

    Supported chart names:
    `category_pie` · `category_bar` · `monthly_trend` · `monthly_stacked` ·
    `weekly_sparkline` · `merchant_bar` · `day_of_week` ·
    `daily_heatmap` · `cashflow` · `savings_gauge`
    """
    if chart_name not in CHART_NAMES:
        from fastapi import HTTPException
        raise HTTPException(
            status_code=400,
            detail=f"Unknown chart: {chart_name!r}. Available: {CHART_NAMES}",
        )
    txns   = await _get_transactions(current_user.id, db)
    engine = _make_engine(txns, current_user)
    return engine.chart_data(date_from, date_to, chart=chart_name)


# ════════════════════════════════════════════════════════════════════════════
# PERIOD COMPARISON
# ════════════════════════════════════════════════════════════════════════════

@router.get("/comparison")
async def get_comparison(
    date_from:    DateFrom = None,
    date_to:      DateTo   = None,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Period-over-period comparison (current vs. equivalent prior period).

    For each KPI (total_spent, total_income, net_balance, avg_transaction)
    and each category/merchant, returns:
    - `current`        — value in current period
    - `previous`       — value in prior period
    - `delta`          — absolute change
    - `pct_change`     — percentage change
    - `direction`      — "up" | "down" | "flat"
    - `is_improvement` — True when the direction is favourable
    """
    txns   = await _get_transactions(current_user.id, db)
    engine = _make_engine(txns, current_user)
    full   = engine.compute(date_from, date_to, include_charts=False, include_comparison=True)
    return full["comparison"]


# ════════════════════════════════════════════════════════════════════════════
# HEALTH SCORE  (delegated to existing service)
# ════════════════════════════════════════════════════════════════════════════

@router.get("/health-score", response_model=HealthScoreResponse)
async def get_health_score(
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Financial health score (0–100) with grade, breakdown, and suggestions."""
    txns = await _get_transactions(current_user.id, db)
    return compute_health_score(txns, current_user.monthly_income)


# ════════════════════════════════════════════════════════════════════════════
# INSIGHTS  (delegated to existing service)
# ════════════════════════════════════════════════════════════════════════════

@router.get("/insights")
async def get_insights(
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Natural-language financial insights from the user's analytics."""
    txns      = await _get_transactions(current_user.id, db)
    analytics = compute_analytics(txns)
    return generate_insights(analytics, current_user.monthly_income)


# ════════════════════════════════════════════════════════════════════════════
# PREDICTIONS  (delegated to ML forecaster)
# ════════════════════════════════════════════════════════════════════════════

@router.get("/predictions")
async def get_predictions(
    days:         int = Query(30, ge=7, le=90),
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Quick in-memory balance forecast. For persisted runs use /api/predictions."""
    txns   = await _get_transactions(current_user.id, db)
    points = predict_balance(txns, horizon_days=days)
    return [p.model_dump() for p in points]
