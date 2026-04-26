"""
api/routes/health_score.py — Financial health score API.

Routes
──────
GET /api/health/score          Full health report (8 dimensions + charts + roadmap)
GET /api/health/summary        Lightweight score + grade + top suggestions
GET /api/health/dimensions     Per-dimension breakdown only
GET /api/health/roadmap        Improvement actions sorted by impact
GET /api/health/trend          Monthly score trend
GET /api/health/charts/{name}  Single chart payload
GET /api/health/charts         All chart payloads
"""
from __future__ import annotations
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.middleware.auth import get_current_user
from db.session import get_db
from models.user import User
from models.transaction import Transaction
from models.schemas import HealthScoreResponse, FullHealthReportOut
from services.health_engine import HealthScorer, HealthReport
from services.health_score import compute_health_score

router = APIRouter(prefix="/api/health", tags=["Health Score"])

CHART_NAMES = ["radar", "dimension_bar", "gauge", "trend_line", "dimension_table"]


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _get_transactions(user_id: int, db: AsyncSession) -> list[Transaction]:
    result = await db.execute(
        select(Transaction).where(Transaction.user_id == user_id)
    )
    return result.scalars().all()


def _make_scorer(transactions: list[Transaction], user: User) -> HealthScorer:
    return HealthScorer(
        transactions   = transactions,
        monthly_income = user.monthly_income,
        savings_goal   = getattr(user, "savings_goal", 0.0),
        currency       = getattr(user, "currency", "INR"),
    )


def _report_to_dict(report: HealthReport) -> dict:
    """Serialise HealthReport to a JSON-safe dict."""
    return {
        "score":        report.score,
        "grade":        report.grade,
        "status":       report.status,
        "percentile":   report.percentile,
        "dimensions": [
            {
                "key":         d.key,
                "name":        d.name,
                "raw_score":   d.raw_score,
                "max_score":   d.max_score,
                "ratio":       d.ratio,
                "grade":       d.grade,
                "status":      d.status,
                "value":       d.value,
                "value_label": d.value_label,
                "signals":     d.signals,
                "benchmark":   d.benchmark,
            }
            for d in report.dimensions
        ],
        "strongest":             report.strongest,
        "weakest":               report.weakest,
        "total_spent":           report.total_spent,
        "total_income":          report.total_income,
        "net_balance":           report.net_balance,
        "savings_amount":        report.savings_amount,
        "avg_monthly_spend":     report.avg_monthly_spend,
        "effective_income":      report.effective_income,
        "improvement_actions": [
            {
                "priority":       a.priority,
                "dimension":      a.dimension,
                "title":          a.title,
                "description":    a.description,
                "potential_gain": a.potential_gain,
                "effort":         a.effort,
                "icon":           a.icon,
            }
            for a in report.improvement_actions
        ],
        "monthly_trend": [
            {
                "month":        s.month,
                "label":        s.label,
                "score":        s.score,
                "grade":        s.grade,
                "total_spent":  s.total_spent,
                "total_income": s.total_income,
                "savings_rate": s.savings_rate,
            }
            for s in report.monthly_trend
        ],
        "charts":            report.charts,
        "computed_at":       report.computed_at.isoformat(),
        "data_quality":      report.data_quality,
        "months_of_data":    report.months_of_data,
        "transaction_count": report.transaction_count,
    }


# ════════════════════════════════════════════════════════════════════════════
# ROUTES
# ════════════════════════════════════════════════════════════════════════════

@router.get("/score")
async def get_full_health_score(
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Full financial health report.

    Scores 8 dimensions:
    1. **Savings Rate** (20 pts) — what % of income you save
    2. **Emergency Readiness** (15 pts) — months of expenses in reserve
    3. **Subscription Burden** (15 pts) — subscriptions as % of income
    4. **Spending Consistency** (12 pts) — day-to-day volatility (CV)
    5. **Debt & Bills Load** (12 pts) — fixed obligations as % of income
    6. **Income Stability** (10 pts) — month-to-month income variation
    7. **Discretionary Control** (8 pts) — lifestyle spend share
    8. **Budget Adherence** (8 pts) — actual vs. target spend

    Returns composite score (0–100), grade (A–F), peer percentile,
    improvement roadmap sorted by impact, monthly trend, and all chart JSON.
    """
    txns   = await _get_transactions(current_user.id, db)
    scorer = _make_scorer(txns, current_user)
    report = scorer.compute()
    return _report_to_dict(report)


@router.get("/summary")
async def get_health_summary(
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Lightweight health summary for header cards.
    Returns score, grade, status, percentile, strongest/weakest dimension,
    and top 3 improvement actions. No chart JSON included.
    """
    txns   = await _get_transactions(current_user.id, db)
    scorer = _make_scorer(txns, current_user)
    report = scorer.compute()

    return {
        "score":      report.score,
        "grade":      report.grade,
        "status":     report.status,
        "percentile": report.percentile,
        "strongest":  report.strongest,
        "weakest":    report.weakest,
        "top_signals": [
            sig
            for d in report.dimensions
            for sig in d.signals
        ][:3],
        "top_actions": [
            {
                "title":          a.title,
                "potential_gain": a.potential_gain,
                "effort":         a.effort,
                "icon":           a.icon,
            }
            for a in report.improvement_actions[:3]
        ],
        "data_quality":   report.data_quality,
        "months_of_data": report.months_of_data,
        "computed_at":    report.computed_at.isoformat(),
    }


@router.get("/dimensions")
async def get_dimensions(
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Per-dimension breakdown with scores, grades, diagnostic signals,
    and benchmark comparisons.
    """
    txns   = await _get_transactions(current_user.id, db)
    scorer = _make_scorer(txns, current_user)
    report = scorer.compute()

    return {
        "score":      report.score,
        "grade":      report.grade,
        "dimensions": [
            {
                "key":         d.key,
                "name":        d.name,
                "raw_score":   d.raw_score,
                "max_score":   d.max_score,
                "ratio":       d.ratio,
                "grade":       d.grade,
                "status":      d.status,
                "value":       d.value,
                "value_label": d.value_label,
                "signals":     d.signals,
                "benchmark":   d.benchmark,
                "pct_of_max":  round(d.ratio * 100, 1),
            }
            for d in report.dimensions
        ],
        "strongest": report.strongest,
        "weakest":   report.weakest,
    }


@router.get("/roadmap")
async def get_improvement_roadmap(
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Prioritised improvement action plan, sorted by potential score gain.

    Each action includes:
    - `priority`       — rank (1 = highest impact)
    - `title`          — concise action title
    - `description`    — detailed explanation with specific numbers
    - `potential_gain` — estimated extra score points
    - `effort`         — "quick" | "medium" | "long-term"
    - `icon`           — emoji for UI display
    """
    txns   = await _get_transactions(current_user.id, db)
    scorer = _make_scorer(txns, current_user)
    report = scorer.compute()

    return {
        "current_score":     report.score,
        "potential_score":   min(100, report.score + sum(a.potential_gain for a in report.improvement_actions)),
        "actions": [
            {
                "priority":       a.priority,
                "dimension":      a.dimension,
                "title":          a.title,
                "description":    a.description,
                "potential_gain": a.potential_gain,
                "effort":         a.effort,
                "icon":           a.icon,
            }
            for a in report.improvement_actions
        ],
        "total_actions": len(report.improvement_actions),
    }


@router.get("/trend")
async def get_health_trend(
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Month-by-month health score trend.
    Each entry includes score, grade, total spent/income, and savings rate.
    Useful for showing whether financial health is improving or declining.
    """
    txns   = await _get_transactions(current_user.id, db)
    scorer = _make_scorer(txns, current_user)
    report = scorer.compute()

    trend = report.monthly_trend
    if len(trend) >= 2:
        first, last = trend[0], trend[-1]
        delta_score = last.score - first.score
        trend_direction = (
            "improving" if delta_score > 5 else
            "declining" if delta_score < -5 else
            "stable"
        )
    else:
        delta_score     = 0
        trend_direction = "stable"

    return {
        "trend":           [
            {
                "month":        s.month,
                "label":        s.label,
                "score":        s.score,
                "grade":        s.grade,
                "total_spent":  s.total_spent,
                "total_income": s.total_income,
                "savings_rate": s.savings_rate,
            }
            for s in trend
        ],
        "months_available": len(trend),
        "trend_direction":  trend_direction,
        "score_change":     delta_score,
        "chart":            report.charts.get("trend_line", {}),
    }


@router.get("/charts")
async def get_all_health_charts(
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    All chart payloads for the health score dashboard tab.

    Available charts:
    - `gauge`           — arc gauge showing overall score
    - `radar`           — spider/radar chart across 8 dimensions
    - `dimension_bar`   — horizontal bar chart per dimension
    - `trend_line`      — line chart showing monthly score history
    - `dimension_table` — structured table data for custom rendering
    """
    txns   = await _get_transactions(current_user.id, db)
    scorer = _make_scorer(txns, current_user)
    report = scorer.compute()
    return report.charts


@router.get("/charts/{chart_name}")
async def get_single_health_chart(
    chart_name:   str,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Single chart payload by name."""
    if chart_name not in CHART_NAMES:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown chart: {chart_name!r}. Available: {CHART_NAMES}",
        )
    txns   = await _get_transactions(current_user.id, db)
    scorer = _make_scorer(txns, current_user)
    report = scorer.compute()
    chart  = report.charts.get(chart_name)
    if chart is None:
        raise HTTPException(status_code=404, detail=f"Chart {chart_name!r} not available.")
    return {chart_name: chart}


# ── Legacy compatible endpoint (kept for analytics route) ─────────────────────

@router.get("/legacy", response_model=HealthScoreResponse)
async def get_legacy_health_score(
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Legacy health score format (compatible with existing dashboard widgets)."""
    txns = await _get_transactions(current_user.id, db)
    return compute_health_score(txns, current_user.monthly_income)
