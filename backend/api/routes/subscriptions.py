"""
api/routes/subscriptions.py — Subscription detection, CRUD, and portfolio analytics.

Routes
──────
GET    /api/subscriptions/              List persisted subscriptions (DB)
POST   /api/subscriptions/              Manually create subscription
GET    /api/subscriptions/summary       Aggregate cost summary
GET    /api/subscriptions/portfolio     Full portfolio analysis with charts
GET    /api/subscriptions/detect        Run detector live (without saving)
POST   /api/subscriptions/sync          Re-detect and upsert to DB
GET    /api/subscriptions/upcoming      Charges due in the next N days
GET    /api/subscriptions/alerts        Active cost/churn alerts
GET    /api/subscriptions/churned       Subscriptions that appear cancelled
GET    /api/subscriptions/:id           Get one subscription
PATCH  /api/subscriptions/:id           Update subscription
POST   /api/subscriptions/:id/cancel    Mark as cancelled
POST   /api/subscriptions/:id/confirm   Mark as user-verified
DELETE /api/subscriptions/:id           Delete subscription
"""
from __future__ import annotations
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.middleware.auth import get_current_user
from db.session import get_db
from models.user import User
from models.transaction import Transaction
from models.subscription import Subscription, BillingCycle, DetectionMethod
from models.schemas import (
    MessageResponse, SubscriptionCreate, SubscriptionOut,
    SubscriptionSummary, SubscriptionUpdate,
)
from services.subscription_engine import (
    detect_all, analyse_portfolio,
    DetectedSubscription, SubscriptionPortfolio,
)

router = APIRouter(prefix="/api/subscriptions", tags=["Subscriptions"])


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _get_sub(sub_id: int, user_id: int, db: AsyncSession) -> Subscription:
    result = await db.execute(
        select(Subscription).where(
            and_(Subscription.id == sub_id, Subscription.user_id == user_id)
        )
    )
    sub = result.scalar_one_or_none()
    if not sub:
        raise HTTPException(status_code=404, detail="Subscription not found.")
    return sub


def _cycle_to_enum(value: str) -> BillingCycle:
    try:
        return BillingCycle(value)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Invalid billing_cycle: {value!r}")


def _detected_to_dict(d: DetectedSubscription) -> dict:
    """Serialise DetectedSubscription to a JSON-safe dict for preview endpoints."""
    return {
        "merchant":            d.merchant,
        "display_name":        d.display_name,
        "cycle":               d.cycle,
        "avg_amount":          d.avg_amount,
        "min_amount":          d.min_amount,
        "max_amount":          d.max_amount,
        "monthly_equivalent":  d.monthly_equivalent,
        "currency":            d.currency,
        "occurrence_count":    d.occurrence_count,
        "confidence":          d.confidence,
        "periodicity_score":   d.periodicity_score,
        "amount_consistency":  d.amount_consistency,
        "gap_stats":           d.gap_stats,
        "first_seen":          str(d.first_seen.date()),
        "last_charged":        str(d.last_charged.date()),
        "next_billing_date":   str(d.next_billing_date.date()) if d.next_billing_date else None,
        "days_until_charge":   d.days_until_charge,
        "churn": {
            "is_churned":      d.churn.is_churned,
            "days_overdue":    d.churn.days_overdue,
            "confidence":      d.churn.confidence,
            "expected_charge": d.churn.expected_charge,
        },
        "transaction_ids":     d.transaction_ids,
        "category":            d.category,
        "logo_emoji":          d.logo_emoji,
        "website_url":         d.website_url,
        "is_known_service":    d.is_known_service,
    }


# ── Detection helpers ─────────────────────────────────────────────────────────

async def _fetch_transactions(user_id: int, db: AsyncSession) -> list[Transaction]:
    result = await db.execute(select(Transaction).where(Transaction.user_id == user_id))
    return result.scalars().all()


async def _fetch_subscriptions(user_id: int, db: AsyncSession, active_only: bool = False):
    q = select(Subscription).where(Subscription.user_id == user_id)
    if active_only:
        q = q.where(Subscription.is_active == True)
    q = q.order_by(Subscription.monthly_equivalent.desc())
    result = await db.execute(q)
    return result.scalars().all()


# ════════════════════════════════════════════════════════════════════════════
# LIVE DETECTION (no DB writes)
# ════════════════════════════════════════════════════════════════════════════

@router.get("/detect")
async def run_detection(
    min_confidence: float = Query(0.55, ge=0.0, le=1.0),
    current_user:   User         = Depends(get_current_user),
    db:             AsyncSession = Depends(get_db),
):
    """
    Run the subscription detector over all transactions and return results
    without saving anything to the database.

    Useful for previewing what would be synced before committing.

    Returns detected subscriptions with full gap statistics, confidence
    scores, next billing predictions, and churn analysis.
    """
    transactions = await _fetch_transactions(current_user.id, db)
    detected     = detect_all(
        transactions,
        currency       = getattr(current_user, "currency", "INR"),
        min_confidence = min_confidence,
    )

    return {
        "detected":         [_detected_to_dict(d) for d in detected],
        "total":            len(detected),
        "active":           sum(1 for d in detected if not d.churn.is_churned),
        "churned":          sum(1 for d in detected if d.churn.is_churned),
        "total_monthly":    round(sum(d.monthly_equivalent for d in detected if not d.churn.is_churned), 2),
        "known_services":   sum(1 for d in detected if d.is_known_service),
    }


# ════════════════════════════════════════════════════════════════════════════
# PORTFOLIO ANALYSIS
# ════════════════════════════════════════════════════════════════════════════

@router.get("/portfolio")
async def get_portfolio(
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Full subscription portfolio analysis.

    Returns:
    - Total monthly and annual costs
    - Burden as % of income with level (low/moderate/high/critical)
    - Spending by category
    - Upcoming charges (next 30 days)
    - Cost alerts (high burden, price increases, duplicates)
    - Optimisation tips (annual switch, cancel unused)
    - Chart-ready JSON (category pie, cost bar, upcoming timeline)
    """
    transactions = await _fetch_transactions(current_user.id, db)
    detected     = detect_all(transactions, currency=getattr(current_user, "currency", "INR"))
    portfolio    = analyse_portfolio(
        detected,
        monthly_income = current_user.monthly_income,
        currency       = getattr(current_user, "currency", "INR"),
    )

    return {
        "total_detected":      portfolio.total_detected,
        "active_count":        portfolio.active_count,
        "churned_count":       portfolio.churned_count,
        "known_service_count": portfolio.known_service_count,
        "total_monthly_cost":  portfolio.total_monthly_cost,
        "total_annual_cost":   portfolio.total_annual_cost,
        "currency":            portfolio.currency,
        "pct_of_income":       portfolio.pct_of_income,
        "income_burden_level": portfolio.income_burden_level,
        "category_breakdown":  portfolio.category_breakdown,
        "upcoming_charges":    [
            {
                "merchant":    u.merchant,
                "amount":      u.amount,
                "currency":    u.currency,
                "days_until":  u.days_until,
                "charge_date": u.charge_date,
                "category":    u.category,
                "logo_emoji":  u.logo_emoji,
            }
            for u in portfolio.upcoming_charges
        ],
        "upcoming_total": portfolio.upcoming_total,
        "alerts": [
            {
                "alert_type": a.alert_type,
                "severity":   a.severity,
                "title":      a.title,
                "message":    a.message,
                "merchant":   a.merchant,
                "amount":     a.amount,
            }
            for a in portfolio.alerts
        ],
        "optimisation_tips": [
            {
                "tip_type":         t.tip_type,
                "merchant":         t.merchant,
                "title":            t.title,
                "message":          t.message,
                "saving_per_month": t.saving_per_month,
            }
            for t in portfolio.optimisation_tips
        ],
        "charts": portfolio.charts,
    }


@router.get("/upcoming")
async def get_upcoming(
    days:         int  = Query(30, ge=1, le=90),
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Subscriptions due for payment in the next N days (default 30).
    Sorted by days_until ascending.
    """
    transactions = await _fetch_transactions(current_user.id, db)
    detected     = detect_all(transactions, currency=getattr(current_user, "currency", "INR"))
    active       = [d for d in detected if not d.churn.is_churned]

    upcoming = [
        d for d in active
        if d.days_until_charge is not None and 0 <= d.days_until_charge <= days
    ]
    upcoming.sort(key=lambda d: d.days_until_charge)

    return {
        "upcoming": [
            {
                "merchant":       d.display_name,
                "amount":         d.avg_amount,
                "cycle":          d.cycle,
                "days_until":     d.days_until_charge,
                "charge_date":    str(d.next_billing_date.date()) if d.next_billing_date else None,
                "category":       d.category,
                "logo_emoji":     d.logo_emoji,
                "monthly_cost":   d.monthly_equivalent,
                "confidence":     d.confidence,
            }
            for d in upcoming
        ],
        "total":      len(upcoming),
        "total_amount": round(sum(d.avg_amount for d in upcoming), 2),
        "window_days": days,
    }


@router.get("/alerts")
async def get_alerts(
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Active cost and churn alerts for the subscription portfolio.
    """
    transactions = await _fetch_transactions(current_user.id, db)
    detected     = detect_all(transactions, currency=getattr(current_user, "currency", "INR"))
    portfolio    = analyse_portfolio(detected, monthly_income=current_user.monthly_income)

    return {
        "alerts": [
            {
                "alert_type": a.alert_type,
                "severity":   a.severity,
                "title":      a.title,
                "message":    a.message,
                "merchant":   a.merchant,
                "amount":     a.amount,
            }
            for a in portfolio.alerts
        ],
        "total": len(portfolio.alerts),
    }


@router.get("/churned")
async def get_churned(
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Subscriptions that appear to have been cancelled or lapsed.
    These are recurring payments that haven't been charged when expected.
    """
    transactions = await _fetch_transactions(current_user.id, db)
    detected     = detect_all(transactions, currency=getattr(current_user, "currency", "INR"))
    churned      = [d for d in detected if d.churn.is_churned]

    return {
        "churned": [
            {
                "merchant":       d.display_name,
                "avg_amount":     d.avg_amount,
                "cycle":          d.cycle,
                "last_charged":   str(d.last_charged.date()),
                "expected_charge":d.churn.expected_charge,
                "days_overdue":   d.churn.days_overdue,
                "churn_confidence":d.churn.confidence,
                "occurrence_count":d.occurrence_count,
                "category":       d.category,
            }
            for d in churned
        ],
        "total": len(churned),
    }


# ════════════════════════════════════════════════════════════════════════════
# SYNC TO DB
# ════════════════════════════════════════════════════════════════════════════

@router.post("/sync")
async def sync_subscriptions(
    min_confidence: float = Query(0.60, ge=0.0, le=1.0),
    current_user:   User         = Depends(get_current_user),
    db:             AsyncSession = Depends(get_db),
):
    """
    Re-run the detector and upsert results into the subscriptions table.

    - New detected subscriptions → INSERT
    - Existing subscriptions (same merchant) → UPDATE amounts / dates
    - Manually-added subscriptions → never overwritten (detection_method=manual)

    Returns counts of created, updated, and unchanged records.
    """
    transactions = await _fetch_transactions(current_user.id, db)
    detected     = detect_all(
        transactions,
        currency       = getattr(current_user, "currency", "INR"),
        min_confidence = min_confidence,
    )

    existing_result = await db.execute(
        select(Subscription).where(Subscription.user_id == current_user.id)
    )
    existing = {
        s.merchant.lower().strip(): s
        for s in existing_result.scalars().all()
    }

    created = updated = unchanged = 0

    for det in detected:
        key = det.normalised_key

        if key in existing:
            sub = existing[key]
            if sub.detection_method == DetectionMethod.MANUAL:
                unchanged += 1
                continue

            changed = False
            if abs(sub.amount - det.avg_amount) > 0.01:
                sub.amount = det.avg_amount
                changed = True
            if sub.occurrence_count != det.occurrence_count:
                sub.occurrence_count = det.occurrence_count
                changed = True
            if det.last_charged:
                if sub.last_charged_at is None or det.last_charged > sub.last_charged_at:
                    sub.last_charged_at = det.last_charged
                    changed = True
            if det.next_billing_date:
                sub.next_billing_date = det.next_billing_date
                changed = True

            sub.monthly_equivalent    = det.monthly_equivalent
            sub.detection_confidence  = det.confidence
            sub.updated_at            = datetime.now(timezone.utc)

            if changed:
                updated += 1
            else:
                unchanged += 1
        else:
            # New subscription detected
            cycle = _cycle_to_enum(det.cycle)
            sub = Subscription(
                user_id              = current_user.id,
                merchant             = det.merchant,
                display_name         = det.display_name,
                amount               = det.avg_amount,
                currency             = det.currency,
                billing_cycle        = cycle,
                monthly_equivalent   = det.monthly_equivalent,
                category             = det.category,
                detection_method     = DetectionMethod.AUTOMATIC,
                detection_confidence = det.confidence,
                occurrence_count     = det.occurrence_count,
                first_seen_at        = det.first_seen,
                last_charged_at      = det.last_charged,
                next_billing_date    = det.next_billing_date,
                logo_url             = det.logo_emoji,
                is_active            = not det.churn.is_churned,
            )
            sub.monthly_equivalent = sub.calculate_monthly_equivalent()
            db.add(sub)
            created += 1

    await db.flush()

    return {
        "created":        created,
        "updated":        updated,
        "unchanged":      unchanged,
        "total_detected": len(detected),
    }


# ════════════════════════════════════════════════════════════════════════════
# PERSISTED SUBSCRIPTION CRUD
# ════════════════════════════════════════════════════════════════════════════

@router.get("/", response_model=list[SubscriptionOut])
async def list_subscriptions(
    active_only:  bool = True,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """List persisted subscriptions from the database."""
    return await _fetch_subscriptions(current_user.id, db, active_only)


@router.get("/summary", response_model=SubscriptionSummary)
async def subscription_summary(
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Aggregate monthly cost and category statistics."""
    subs = await _fetch_subscriptions(current_user.id, db, active_only=True)
    total_monthly = sum(s.monthly_equivalent for s in subs)

    cat_totals: dict[str, float] = {}
    for s in subs:
        cat_totals[s.category] = cat_totals.get(s.category, 0.0) + s.monthly_equivalent
    top_category = max(cat_totals, key=cat_totals.get) if cat_totals else "Subscriptions"

    return SubscriptionSummary(
        total_subscriptions = len(subs),
        active_count        = len([s for s in subs if s.is_active]),
        total_monthly_cost  = round(total_monthly, 2),
        currency            = getattr(current_user, "currency", "INR"),
        top_category        = top_category,
        items               = subs,
    )


@router.post("/", response_model=SubscriptionOut, status_code=status.HTTP_201_CREATED)
async def create_subscription(
    payload:      SubscriptionCreate,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Manually add a subscription that was not auto-detected."""
    cycle = _cycle_to_enum(payload.billing_cycle)
    sub = Subscription(
        user_id              = current_user.id,
        merchant             = payload.merchant,
        display_name         = payload.display_name,
        amount               = payload.amount,
        currency             = payload.currency,
        billing_cycle        = cycle,
        category             = payload.category,
        detection_method     = DetectionMethod.MANUAL,
        detection_confidence = 1.0,
        logo_url             = payload.logo_url,
        website_url          = payload.website_url,
        notes                = payload.notes,
        is_confirmed         = True,
    )
    sub.monthly_equivalent = sub.calculate_monthly_equivalent()
    db.add(sub)
    await db.flush()
    return sub


@router.get("/{sub_id}", response_model=SubscriptionOut)
async def get_subscription(
    sub_id:       int,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    return await _get_sub(sub_id, current_user.id, db)


@router.patch("/{sub_id}", response_model=SubscriptionOut)
async def update_subscription(
    sub_id:       int,
    payload:      SubscriptionUpdate,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Partially update a subscription. Recalculates monthly_equivalent if amount/cycle changes."""
    sub = await _get_sub(sub_id, current_user.id, db)

    update_fields = payload.model_dump(exclude_none=True)
    if "billing_cycle" in update_fields:
        update_fields["billing_cycle"] = _cycle_to_enum(update_fields["billing_cycle"])

    for field, value in update_fields.items():
        setattr(sub, field, value)

    sub.monthly_equivalent = sub.calculate_monthly_equivalent()
    sub.updated_at = datetime.now(timezone.utc)
    await db.flush()
    return sub


@router.post("/{sub_id}/cancel", response_model=SubscriptionOut)
async def cancel_subscription(
    sub_id:       int,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Mark a subscription as cancelled."""
    sub = await _get_sub(sub_id, current_user.id, db)
    if sub.is_cancelled:
        raise HTTPException(status_code=400, detail="Subscription already cancelled.")
    sub.cancel()
    await db.flush()
    return sub


@router.post("/{sub_id}/confirm", response_model=SubscriptionOut)
async def confirm_subscription(
    sub_id:       int,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Mark a subscription as user-verified (is_confirmed=True)."""
    sub = await _get_sub(sub_id, current_user.id, db)
    sub.is_confirmed = True
    sub.updated_at   = datetime.now(timezone.utc)
    await db.flush()
    return sub


@router.delete("/{sub_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_subscription(
    sub_id:       int,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    sub = await _get_sub(sub_id, current_user.id, db)
    await db.delete(sub)
from __future__ import annotations
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.middleware.auth import get_current_user
from db.session import get_db
from models.user import User
from models.transaction import Transaction
from models.subscription import Subscription, BillingCycle, DetectionMethod
from models.schemas import (
    MessageResponse, SubscriptionCreate, SubscriptionOut,
    SubscriptionSummary, SubscriptionUpdate,
)
from services.subscription_detector import detect_subscriptions

router = APIRouter(prefix="/api/subscriptions", tags=["Subscriptions"])


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _get_sub(sub_id: int, user_id: int, db: AsyncSession) -> Subscription:
    result = await db.execute(
        select(Subscription).where(
            and_(Subscription.id == sub_id, Subscription.user_id == user_id)
        )
    )
    sub = result.scalar_one_or_none()
    if not sub:
        raise HTTPException(status_code=404, detail="Subscription not found.")
    return sub


def _cycle_to_enum(value: str) -> BillingCycle:
    try:
        return BillingCycle(value)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Invalid billing_cycle: {value!r}")


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get("/", response_model=list[SubscriptionOut])
async def list_subscriptions(
    active_only: bool = True,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all subscriptions. Filter to active-only by default."""
    q = select(Subscription).where(Subscription.user_id == current_user.id)
    if active_only:
        q = q.where(Subscription.is_active == True)
    q = q.order_by(Subscription.monthly_equivalent.desc())
    result = await db.execute(q)
    return result.scalars().all()


@router.get("/summary", response_model=SubscriptionSummary)
async def subscription_summary(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Aggregate monthly cost and statistics across all active subscriptions."""
    result = await db.execute(
        select(Subscription).where(
            and_(Subscription.user_id == current_user.id, Subscription.is_active == True)
        )
    )
    subs = result.scalars().all()

    total_monthly = sum(s.monthly_equivalent for s in subs)

    # Top category by spend
    cat_totals: dict[str, float] = {}
    for s in subs:
        cat_totals[s.category] = cat_totals.get(s.category, 0.0) + s.monthly_equivalent
    top_category = max(cat_totals, key=cat_totals.get) if cat_totals else "Subscriptions"

    return SubscriptionSummary(
        total_subscriptions=len(subs),
        active_count=len([s for s in subs if s.is_active]),
        total_monthly_cost=round(total_monthly, 2),
        currency=current_user.currency,
        top_category=top_category,
        items=subs,
    )


@router.post("/", response_model=SubscriptionOut, status_code=status.HTTP_201_CREATED)
async def create_subscription(
    payload: SubscriptionCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Manually add a subscription (not auto-detected)."""
    cycle = _cycle_to_enum(payload.billing_cycle)
    sub = Subscription(
        user_id             = current_user.id,
        merchant            = payload.merchant,
        display_name        = payload.display_name,
        amount              = payload.amount,
        currency            = payload.currency,
        billing_cycle       = cycle,
        category            = payload.category,
        detection_method    = DetectionMethod.MANUAL,
        detection_confidence= 1.0,
        logo_url            = payload.logo_url,
        website_url         = payload.website_url,
        notes               = payload.notes,
        is_confirmed        = True,
    )
    sub.monthly_equivalent = sub.calculate_monthly_equivalent()
    db.add(sub)
    await db.flush()
    return sub


@router.get("/{sub_id}", response_model=SubscriptionOut)
async def get_subscription(
    sub_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve a single subscription by ID."""
    return await _get_sub(sub_id, current_user.id, db)


@router.patch("/{sub_id}", response_model=SubscriptionOut)
async def update_subscription(
    sub_id: int,
    payload: SubscriptionUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Partially update a subscription. Recalculates monthly_equivalent if amount/cycle changes."""
    sub = await _get_sub(sub_id, current_user.id, db)

    update_fields = payload.model_dump(exclude_none=True)
    if "billing_cycle" in update_fields:
        update_fields["billing_cycle"] = _cycle_to_enum(update_fields["billing_cycle"])

    for field, value in update_fields.items():
        setattr(sub, field, value)

    # Recompute normalised monthly cost
    sub.monthly_equivalent = sub.calculate_monthly_equivalent()
    sub.updated_at = datetime.now(timezone.utc)
    await db.flush()
    return sub


@router.post("/{sub_id}/cancel", response_model=SubscriptionOut)
async def cancel_subscription(
    sub_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Mark a subscription as cancelled. Sets is_active=False and records cancellation date."""
    sub = await _get_sub(sub_id, current_user.id, db)
    if sub.is_cancelled:
        raise HTTPException(status_code=400, detail="Subscription already cancelled.")
    sub.cancel()
    await db.flush()
    return sub


@router.delete("/{sub_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_subscription(
    sub_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Permanently delete a subscription record."""
    sub = await _get_sub(sub_id, current_user.id, db)
    await db.delete(sub)


@router.post("/sync", response_model=dict)
async def sync_subscriptions(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Re-run the subscription detection engine and upsert results.
    New subscriptions are inserted; existing ones are updated.
    Returns counts of created, updated, and unchanged.
    """
    # Fetch all user transactions
    txn_result = await db.execute(
        select(Transaction).where(Transaction.user_id == current_user.id)
    )
    transactions = txn_result.scalars().all()
    detected = detect_subscriptions(transactions)

    # Fetch existing subscriptions keyed by normalised merchant
    existing_result = await db.execute(
        select(Subscription).where(Subscription.user_id == current_user.id)
    )
    existing = {s.merchant.lower().strip(): s for s in existing_result.scalars().all()}

    created = updated = unchanged = 0

    for det in detected:
        key   = det["merchant"].lower().strip()
        cycle = _map_frequency_to_cycle(det["frequency"])

        if key in existing:
            sub = existing[key]
            old_amount = sub.amount
            sub.amount            = det["avg_amount"]
            sub.occurrence_count  = det["occurrences"]
            sub.last_charged_at   = datetime.fromisoformat(det["last_charged"])
            sub.monthly_equivalent = sub.calculate_monthly_equivalent()
            sub.updated_at        = datetime.now(timezone.utc)
            if sub.amount != old_amount:
                updated += 1
            else:
                unchanged += 1
        else:
            sub = Subscription(
                user_id             = current_user.id,
                merchant            = det["merchant"],
                display_name        = det["merchant"],
                amount              = det["avg_amount"],
                currency            = current_user.currency,
                billing_cycle       = cycle,
                category            = det.get("category", "Subscriptions"),
                detection_method    = DetectionMethod.AUTOMATIC,
                detection_confidence= 0.85,
                occurrence_count    = det["occurrences"],
                last_charged_at     = datetime.fromisoformat(det["last_charged"]),
            )
            sub.monthly_equivalent = sub.calculate_monthly_equivalent()
            db.add(sub)
            created += 1

    await db.flush()
    return {
        "created":   created,
        "updated":   updated,
        "unchanged": unchanged,
        "total_detected": len(detected),
    }


def _map_frequency_to_cycle(freq: str) -> BillingCycle:
    return {
        "weekly":    BillingCycle.WEEKLY,
        "monthly":   BillingCycle.MONTHLY,
        "quarterly": BillingCycle.QUARTERLY,
        "annual":    BillingCycle.ANNUAL,
    }.get(freq, BillingCycle.MONTHLY)
