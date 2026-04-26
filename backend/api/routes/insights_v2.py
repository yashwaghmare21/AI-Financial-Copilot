"""
api/routes/insights_v2.py — Natural language insights API (v2).

Routes
──────
GET  /api/insights/generate           Run engine, return insights (not persisted)
GET  /api/insights/profile            Financial persona + spending behaviour profile
GET  /api/insights/savings            Savings & investment recommendations
GET  /api/insights/fraud              Fraud summary (delegates to fraud module)
GET  /api/insights/categories         Category-specific deep-dive insights
GET  /api/insights/trends             Month-over-month trend insights
GET  /api/insights/behaviour          Behaviour and habit pattern insights
POST /api/insights/persist            Generate + persist to financial_insights table
GET  /api/insights/feed               Personalised insight feed (paginated)
"""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.middleware.auth import get_current_user
from db.session import get_db
from models.user import User
from models.transaction import Transaction
from models.financial_insight import (
    FinancialInsight, InsightSource, InsightSeverity, InsightType,
)
from models.schemas import MessageResponse
from services.insight_engine import InsightEngine, InsightBatch
from services.insight_engine.models import InsightCard
from ml.classifiers.profile_classifier import classify_profile
from ml.anomaly.fraud_detector import get_flagged
from services.savings_recommender import generate_recommendations

router = APIRouter(prefix="/api/insights", tags=["Insights"])


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _get_transactions(user_id: int, db: AsyncSession) -> list[Transaction]:
    result = await db.execute(
        select(Transaction).where(Transaction.user_id == user_id)
    )
    return result.scalars().all()


def _make_engine(txns: list[Transaction], user: User) -> InsightEngine:
    return InsightEngine(
        transactions   = txns,
        monthly_income = user.monthly_income,
        savings_goal   = getattr(user, "savings_goal", 0.0),
        currency       = getattr(user, "currency", "INR"),
    )


def _card_to_dict(card: InsightCard) -> dict:
    return {
        "insight_type":  card.insight_type,
        "severity":      card.severity,
        "source_module": card.source_module,
        "priority":      card.priority,
        "title":         card.title,
        "message":       card.message,
        "icon":          card.icon,
        "action_label":  card.action_label,
        "action_url":    card.action_url,
        "metric_key":    card.metric_key,
        "metric_value":  card.metric_value,
        "metric_unit":   card.metric_unit,
        "ttl_days":      card.ttl_days,
    }


def _batch_to_response(batch: InsightBatch) -> dict:
    return {
        "insights":     [_card_to_dict(c) for c in batch.insights],
        "total":        batch.total,
        "by_type":      batch.by_type,
        "by_severity":  batch.by_severity,
        "profile": {
            "persona":           batch.profile.persona,
            "savings_rate":      batch.profile.savings_rate,
            "top_category":      batch.profile.top_category,
            "is_over_budget":    batch.profile.is_over_budget,
            "avg_monthly_spend": batch.profile.avg_monthly_spend,
            "months_of_data":    batch.profile.months_of_data,
            "subscription_pct":  batch.profile.subscription_pct,
        },
        "data_window":  batch.data_window,
        "generated_at": batch.generated_at.isoformat(),
    }


async def _persist_batch(
    batch:   InsightBatch,
    user_id: int,
    db:      AsyncSession,
) -> int:
    """
    Persist an InsightBatch to the financial_insights table.
    - Expires all previous analytics-sourced insights first
    - Inserts fresh insights
    Returns the count of newly inserted insights.
    """
    now    = datetime.now(timezone.utc)
    expire = now + timedelta(days=7)

    # Expire old analytics insights
    existing = await db.execute(
        select(FinancialInsight).where(
            and_(
                FinancialInsight.user_id      == user_id,
                FinancialInsight.source_module.in_([
                    InsightSource.ANALYTICS.value,
                    InsightSource.SAVINGS.value,
                    InsightSource.PROFILE.value,
                ]),
                FinancialInsight.is_dismissed == False,
            )
        )
    )
    for old in existing.scalars().all():
        old.expires_at = now   # expire immediately

    # Type mapping
    type_map = {
        "warning":    InsightType.WARNING,
        "positive":   InsightType.POSITIVE,
        "tip":        InsightType.TIP,
        "neutral":    InsightType.NEUTRAL,
        "alert":      InsightType.ALERT,
        "prediction": InsightType.PREDICTION,
        "milestone":  InsightType.POSITIVE,
    }
    sev_map = {
        "low":    InsightSeverity.LOW,
        "medium": InsightSeverity.MEDIUM,
        "high":   InsightSeverity.HIGH,
    }
    src_map = {
        "analytics":    InsightSource.ANALYTICS,
        "health_score": InsightSource.HEALTH_SCORE,
        "subscriptions":InsightSource.SUBSCRIPTIONS,
        "savings":      InsightSource.SAVINGS,
        "behaviour":    InsightSource.ANALYTICS,
        "predictions":  InsightSource.PREDICTIONS,
        "fraud":        InsightSource.FRAUD,
        "profile":      InsightSource.PROFILE,
    }

    inserted = 0
    for card in batch.insights:
        fi = FinancialInsight(
            user_id      = user_id,
            insight_type = type_map.get(card.insight_type, InsightType.NEUTRAL),
            severity     = sev_map.get(card.severity,      InsightSeverity.LOW),
            source_module= src_map.get(card.source_module, InsightSource.ANALYTICS),
            priority     = card.priority,
            title        = card.title,
            message      = card.message,
            icon         = card.icon,
            action_label = card.action_label,
            action_url   = card.action_url,
            metric_key   = card.metric_key,
            metric_value = card.metric_value,
            metric_unit  = card.metric_unit,
            expires_at   = expire,
            generated_at = now,
        )
        db.add(fi)
        inserted += 1

    await db.flush()
    return inserted


# ════════════════════════════════════════════════════════════════════════════
# ROUTES
# ════════════════════════════════════════════════════════════════════════════

@router.get("/generate")
async def generate_insights(
    max_insights:    int   = Query(12, ge=1, le=20),
    with_forecast:   bool  = Query(False, description="Include ML forecast-based insights"),
    current_user:    User         = Depends(get_current_user),
    db:              AsyncSession = Depends(get_db),
):
    """
    Generate fresh financial insights from transaction history.

    Returns up to `max_insights` insights ranked by priority and severity.
    Each insight includes:
    - `insight_type` — warning | positive | tip | neutral | alert | prediction
    - `severity`     — low | medium | high
    - `priority`     — 1–5 (1 = most urgent)
    - `message`      — natural language advice tailored to your spending profile
    - `icon`         — emoji for UI display
    - `action_*`     — optional call-to-action
    - `metric_*`     — the quantitative data behind the insight
    """
    txns   = await _get_transactions(current_user.id, db)
    engine = _make_engine(txns, current_user)

    forecast_data = None
    if with_forecast:
        try:
            from ml.forecasting.balance_predictor import run_full_forecast
            result       = run_full_forecast(txns, horizon=30)
            forecast_data = {
                "predicted_balance_30d": result.balance_forecast.predicted_end,
                "predicted_spend_30d":   result.spending_forecast.total_forecast_spend,
                "trend_direction":       result.balance_forecast.trend_direction,
            }
        except Exception:
            pass

    batch = engine.generate(forecast_data=forecast_data, max_insights=max_insights)
    return _batch_to_response(batch)


@router.get("/profile")
async def financial_profile(
    current_user: User = Depends(get_current_user),
    db: AsyncSession   = Depends(get_db),
):
    """
    Financial behaviour profile combining persona classification and
    spending pattern insights.

    Returns the persona (Saver / Balanced / Lifestyle / Impulsive),
    key metrics, and personalised recommendations.
    """
    txns    = await _get_transactions(current_user.id, db)
    engine  = _make_engine(txns, current_user)
    batch   = engine.generate(max_insights=5)
    profile = batch.profile

    # Also run the ML profile classifier
    ml_profile = classify_profile(txns, current_user.monthly_income)

    return {
        "persona":           profile.persona,
        "ml_classification": ml_profile,
        "savings_rate":      profile.savings_rate,
        "top_category":      profile.top_category,
        "is_over_budget":    profile.is_over_budget,
        "avg_monthly_spend": profile.avg_monthly_spend,
        "months_of_data":    profile.months_of_data,
        "subscription_pct":  profile.subscription_pct,
        "insights": [
            _card_to_dict(c) for c in batch.insights
            if c.source_module in ("analytics", "behaviour", "profile")
        ][:3],
    }


@router.get("/savings")
async def savings_insights(
    current_user: User = Depends(get_current_user),
    db: AsyncSession   = Depends(get_db),
):
    """
    Savings and investment recommendations with SIP projections.
    """
    txns   = await _get_transactions(current_user.id, db)
    engine = _make_engine(txns, current_user)
    batch  = engine.generate(max_insights=8)

    savings_cards = [
        c for c in batch.insights
        if c.source_module in ("savings", "analytics")
        and c.insight_type in ("tip", "positive", "milestone", "warning")
    ]

    # Also call the existing recommender for SIP details
    recs = generate_recommendations(txns, current_user.monthly_income)

    return {
        "insights":       [_card_to_dict(c) for c in savings_cards],
        "recommendations": recs,
        "profile": {
            "savings_rate":      batch.profile.savings_rate,
            "avg_monthly_spend": batch.profile.avg_monthly_spend,
        },
    }


@router.get("/fraud")
async def fraud_insights(
    current_user: User = Depends(get_current_user),
    db: AsyncSession   = Depends(get_db),
):
    """Fraud risk summary with flagged transactions."""
    from ml.anomaly.fraud_detector import score_transactions
    txns       = await _get_transactions(current_user.id, db)
    all_scores = score_transactions(txns)
    flagged    = get_flagged(txns)
    return {
        "total_scored": len(all_scores),
        "flagged_count": len(flagged),
        "flagged": flagged,
        "all_scores": all_scores,
    }


@router.get("/categories")
async def category_insights(
    current_user: User = Depends(get_current_user),
    db: AsyncSession   = Depends(get_db),
):
    """Category-specific spending insights and benchmarks."""
    txns   = await _get_transactions(current_user.id, db)
    engine = _make_engine(txns, current_user)
    batch  = engine.generate(max_insights=10)

    cat_cards = [
        c for c in batch.insights
        if any(
            cat in c.title
            for cat in ["Food", "Shopping", "Travel", "Bills",
                        "Entertainment", "Subscriptions", "Health", "Education"]
        )
    ]

    return {
        "insights":     [_card_to_dict(c) for c in cat_cards],
        "total":        len(cat_cards),
        "data_window":  batch.data_window,
    }


@router.get("/trends")
async def trend_insights(
    current_user: User = Depends(get_current_user),
    db: AsyncSession   = Depends(get_db),
):
    """Month-over-month spending trend insights."""
    txns   = await _get_transactions(current_user.id, db)
    engine = _make_engine(txns, current_user)
    batch  = engine.generate(max_insights=8)

    trend_cards = [
        c for c in batch.insights
        if any(
            kw in c.title.lower()
            for kw in ["month", "trend", "spike", "progress", "uptrend", "record", "best"]
        )
    ]

    return {
        "insights":    [_card_to_dict(c) for c in trend_cards],
        "data_window": batch.data_window,
        "profile": {"months_of_data": batch.profile.months_of_data},
    }


@router.get("/behaviour")
async def behaviour_insights(
    current_user: User = Depends(get_current_user),
    db: AsyncSession   = Depends(get_db),
):
    """Spending habit and behaviour pattern insights."""
    txns   = await _get_transactions(current_user.id, db)
    engine = _make_engine(txns, current_user)
    batch  = engine.generate(max_insights=8)

    beh_cards = [
        c for c in batch.insights
        if c.source_module == "behaviour"
        or any(kw in c.title.lower() for kw in ["habit", "pattern", "consistent", "spend most"])
    ]

    return {
        "insights": [_card_to_dict(c) for c in beh_cards],
        "profile": {
            "persona":   batch.profile.persona,
            "is_saver":  batch.profile.is_saver,
        },
    }


@router.post("/persist", response_model=MessageResponse)
async def persist_insights(
    max_insights: int = Query(10, ge=1, le=20),
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Generate fresh insights and persist them to the database.
    Previous analytics-sourced insights are expired automatically.
    Returns the count of newly inserted insights.
    """
    txns    = await _get_transactions(current_user.id, db)
    engine  = _make_engine(txns, current_user)
    batch   = engine.generate(max_insights=max_insights)
    count   = await _persist_batch(batch, current_user.id, db)
    return MessageResponse(message=f"Generated and saved {count} fresh insights.")


@router.get("/feed")
async def insight_feed(
    page:           int  = Query(1, ge=1),
    page_size:      int  = Query(10, ge=1, le=30),
    insight_type:   Optional[str] = Query(None, description="Filter by type: warning/positive/tip/alert/neutral"),
    unread_only:    bool = Query(False),
    current_user:   User         = Depends(get_current_user),
    db:             AsyncSession = Depends(get_db),
):
    """
    Personalised insight feed from the database.
    Returns paginated insights sorted by priority and severity.
    """
    now = datetime.now(timezone.utc)

    q = select(FinancialInsight).where(
        and_(
            FinancialInsight.user_id      == current_user.id,
            FinancialInsight.is_dismissed == False,
            (FinancialInsight.expires_at  > now) | (FinancialInsight.expires_at == None),
        )
    )

    if insight_type:
        q = q.where(FinancialInsight.insight_type == insight_type)
    if unread_only:
        q = q.where(FinancialInsight.is_read == False)

    from sqlalchemy import func, desc
    count_result = await db.execute(
        select(func.count()).select_from(q.subquery())
    )
    total = count_result.scalar_one()

    q = q.order_by(
        FinancialInsight.priority.asc(),
        FinancialInsight.generated_at.desc(),
    )
    offset = (page - 1) * page_size
    result = await db.execute(q.offset(offset).limit(page_size))
    items  = result.scalars().all()

    return {
        "items": [
            {
                "id":           fi.id,
                "insight_type": fi.insight_type.value if hasattr(fi.insight_type, "value") else fi.insight_type,
                "severity":     fi.severity.value if hasattr(fi.severity, "value") else fi.severity,
                "priority":     fi.priority,
                "title":        fi.title,
                "message":      fi.message,
                "icon":         fi.icon,
                "action_label": fi.action_label,
                "action_url":   fi.action_url,
                "metric_key":   fi.metric_key,
                "metric_value": fi.metric_value,
                "is_read":      fi.is_read,
                "generated_at": fi.generated_at.isoformat() if fi.generated_at else None,
                "expires_at":   fi.expires_at.isoformat() if fi.expires_at else None,
            }
            for fi in items
        ],
        "total":    total,
        "page":     page,
        "page_size":page_size,
        "has_next": offset + page_size < total,
    }
