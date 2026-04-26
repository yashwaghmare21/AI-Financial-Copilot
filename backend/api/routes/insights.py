"""
api/routes/insights.py — Profile classification, savings recommendations, fraud detection.
"""
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from db.session import get_db
from models.user import User
from models.transaction import Transaction
from api.middleware.auth import get_current_user
from ml.classifiers.profile_classifier import classify_profile
from ml.anomaly.fraud_detector import score_transactions, get_flagged
from services.savings_recommender import generate_recommendations

router = APIRouter(prefix="/api/insights", tags=["Insights"])


async def _txns(user_id: int, db: AsyncSession) -> list[Transaction]:
    result = await db.execute(select(Transaction).where(Transaction.user_id == user_id))
    return result.scalars().all()


@router.get("/profile")
async def financial_profile(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """User financial behavior profile (Saver / Balanced / Lifestyle / Impulsive)."""
    txns = await _txns(current_user.id, db)
    return classify_profile(txns, current_user.monthly_income)


@router.get("/savings")
async def savings_recommendations(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Smart saving recommendations with SIP simulation."""
    txns = await _txns(current_user.id, db)
    return generate_recommendations(txns, current_user.monthly_income)


@router.get("/fraud")
async def fraud_detection(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Fraud risk scores for all transactions. Returns flagged ones separately."""
    txns = await _txns(current_user.id, db)
    all_scores = score_transactions(txns)
    flagged = get_flagged(txns)
    return {
        "total_scored": len(all_scores),
        "flagged_count": len(flagged),
        "flagged": flagged,
        "all_scores": all_scores,
    }
