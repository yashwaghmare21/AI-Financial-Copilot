"""
api/routes/financial_insights.py — Persisted financial insight CRUD.

Routes
──────
GET    /api/financial-insights/           List insights (with filters)
POST   /api/financial-insights/generate   Re-generate and persist fresh insights
GET    /api/financial-insights/:id        Get single insight
POST   /api/financial-insights/mark-read  Mark one or many as read
POST   /api/financial-insights/:id/dismiss  Dismiss an insight
DELETE /api/financial-insights/:id        Delete insight
GET    /api/financial-insights/unread-count  Badge count for UI
"""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.middleware.auth import get_current_user
from db.session import get_db
from models.user import User
from models.transaction import Transaction
from models.financial_insight import (
    FinancialInsight, InsightSource, InsightSeverity, InsightType,
)
from models.schemas import (
    InsightDismiss, InsightMarkRead, InsightOut, MessageResponse,
)
from services.analytics import compute_analytics
from services.health_score import compute_health_score
from services.insights import generate_insights

router = APIRouter(prefix="/api/financial-insights", tags=["Financial Insights"])


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _get_insight(insight_id: int, user_id: int, db: AsyncSession) -> FinancialInsight:
    result = await db.execute(
        select(FinancialInsight).where(
            and_(FinancialInsight.id == insight_id, FinancialInsight.user_id == user_id)
        )
    )
    insight = result.scalar_one_or_none()
    if not insight:
        raise HTTPException(status_code=404, detail="Insight not found.")
    return insight


def _severity_for_type(insight_type: str) -> InsightSeverity:
    return {
        "warning": InsightSeverity.HIGH,
        "alert":   InsightSeverity.HIGH,
        "tip":     InsightSeverity.MEDIUM,
        "positive":InsightSeverity.LOW,
    }.get(insight_type, InsightSeverity.LOW)


def _source_for_type(insight_type: str) -> InsightSource:
    return {
        "warning":    InsightSource.ANALYTICS,
        "tip":        InsightSource.SAVINGS,
        "alert":      InsightSource.FRAUD,
        "prediction": InsightSource.PREDICTIONS,
        "positive":   InsightSource.HEALTH_SCORE,
    }.get(insight_type, InsightSource.ANALYTICS)


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get("/", response_model=list[InsightOut])
async def list_insights(
    unread_only: bool = False,
    dismissed: bool = False,
    insight_type: Optional[str] = None,
    limit: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List persisted insights for the authenticated user."""
    q = select(FinancialInsight).where(FinancialInsight.user_id == current_user.id)

    if unread_only:
        q = q.where(FinancialInsight.is_read == False)
    if not dismissed:
        q = q.where(FinancialInsight.is_dismissed == False)
    if insight_type:
        q = q.where(FinancialInsight.insight_type == insight_type)

    q = q.order_by(
        FinancialInsight.priority.asc(),
        FinancialInsight.generated_at.desc(),
    ).limit(limit)

    result = await db.execute(q)
    return result.scalars().all()


@router.get("/unread-count")
async def unread_count(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return number of unread, non-dismissed insights (badge count)."""
    result = await db.execute(
        select(func.count(FinancialInsight.id)).where(
            and_(
                FinancialInsight.user_id    == current_user.id,
                FinancialInsight.is_read    == False,
                FinancialInsight.is_dismissed == False,
            )
        )
    )
    return {"unread_count": result.scalar_one()}


@router.post("/generate", response_model=list[InsightOut])
async def generate_and_persist_insights(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Re-run the insight engine over current transactions and persist results.
    Existing non-dismissed insights for the same period are soft-replaced
    (expired) before new ones are inserted.
    """
    # Fetch transactions
    txn_result = await db.execute(
        select(Transaction).where(Transaction.user_id == current_user.id)
    )
    transactions = txn_result.scalars().all()

    analytics   = compute_analytics(transactions)
    raw_insights = generate_insights(analytics, current_user.monthly_income)

    # Expire existing active insights from the analytics source
    existing_result = await db.execute(
        select(FinancialInsight).where(
            and_(
                FinancialInsight.user_id      == current_user.id,
                FinancialInsight.is_dismissed == False,
                FinancialInsight.source_module == InsightSource.ANALYTICS,
            )
        )
    )
    for old in existing_result.scalars().all():
        old.expires_at = datetime.now(timezone.utc)

    now    = datetime.now(timezone.utc)
    expiry = now + timedelta(days=7)   # insights are valid for 7 days

    new_insights: list[FinancialInsight] = []
    for idx, raw in enumerate(raw_insights):
        ins_type = raw.get("type", "neutral")
        insight  = FinancialInsight(
            user_id       = current_user.id,
            insight_type  = InsightType(ins_type),
            severity      = _severity_for_type(ins_type),
            source_module = _source_for_type(ins_type),
            priority      = idx + 1,
            title         = raw["title"],
            message       = raw["message"],
            icon          = raw.get("icon"),
            generated_at  = now,
            expires_at    = expiry,
        )
        db.add(insight)
        new_insights.append(insight)

    await db.flush()
    return new_insights


@router.get("/{insight_id}", response_model=InsightOut)
async def get_insight(
    insight_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve a single insight by ID."""
    return await _get_insight(insight_id, current_user.id, db)


@router.post("/mark-read", response_model=MessageResponse)
async def mark_insights_read(
    payload: InsightMarkRead,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Mark one or more insights as read."""
    result = await db.execute(
        select(FinancialInsight).where(
            and_(
                FinancialInsight.id.in_(payload.insight_ids),
                FinancialInsight.user_id == current_user.id,
            )
        )
    )
    marked = 0
    for ins in result.scalars().all():
        if not ins.is_read:
            ins.mark_read()
            marked += 1
    await db.flush()
    return MessageResponse(message=f"Marked {marked} insight(s) as read.")


@router.post("/{insight_id}/dismiss", response_model=MessageResponse)
async def dismiss_insight(
    insight_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Dismiss an insight so it no longer appears in the default feed."""
    insight = await _get_insight(insight_id, current_user.id, db)
    insight.dismiss()
    await db.flush()
    return MessageResponse(message="Insight dismissed.")


@router.delete("/{insight_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_insight(
    insight_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Permanently delete an insight."""
    insight = await _get_insight(insight_id, current_user.id, db)
    await db.delete(insight)
