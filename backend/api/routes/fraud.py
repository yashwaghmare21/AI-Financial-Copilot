"""
api/routes/fraud.py — Fraud detection and anomaly analysis API.

Routes
──────
GET  /api/fraud/scan              Score all transactions, return full portfolio report
GET  /api/fraud/flagged           Only flagged transactions (risk >= medium)
GET  /api/fraud/transaction/{id}  Score a single specific transaction
POST /api/fraud/rescan/{id}       Re-score and update DB fraud fields for one txn
POST /api/fraud/scan-all          Re-score all transactions and persist scores to DB
GET  /api/fraud/summary           Lightweight counts + risk summary
GET  /api/fraud/charts            All fraud dashboard chart payloads
GET  /api/fraud/charts/{name}     Single chart
GET  /api/fraud/signals           Explanation of all 10 signal types
GET  /api/fraud/settings          Current detection thresholds
"""
from __future__ import annotations
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.middleware.auth import get_current_user
from db.session import get_db
from models.user import User
from models.transaction import Transaction
from models.schemas import MessageResponse
from ml.anomaly.ensemble import score_batch, score_single, build_user_context, IsolationForestModel
from ml.anomaly.reporter import build_report

router = APIRouter(prefix="/api/fraud", tags=["Fraud Detection"])

CHART_NAMES = ["risk_donut", "score_histogram", "signal_bar", "monthly_trend"]

# ── Signal documentation ──────────────────────────────────────────────────────
SIGNAL_DOCS = [
    {
        "name":        "amount_spike",
        "label":       "Amount Spike",
        "description": "Transaction amount is statistically anomalous vs your personal mean.",
        "weight":      0.30,
        "thresholds":  {"medium": "z ≥ 2.0", "high": "z ≥ 3.0", "critical": "z ≥ 4.0"},
    },
    {
        "name":        "new_merchant",
        "label":       "New Merchant",
        "description": "First-ever transaction at this merchant — higher risk than known merchants.",
        "weight":      0.15,
        "thresholds":  {"low": "seen once", "medium": "never seen"},
    },
    {
        "name":        "odd_hour",
        "label":       "Odd Hour Transaction",
        "description": "Transaction occurred between midnight and 6 AM — unusual window.",
        "weight":      0.12,
        "thresholds":  {"medium": "00:00–05:59 UTC"},
    },
    {
        "name":        "velocity_burst",
        "label":       "Velocity Burst",
        "description": "Multiple transactions in a short window — possible card compromise.",
        "weight":      0.18,
        "thresholds":  {"high": "4+ in 30 min", "critical": "6+ in 30 min"},
    },
    {
        "name":        "round_large_amount",
        "label":       "Round Large Amount",
        "description": "Large round-number transfer — classic social-engineering indicator.",
        "weight":      0.08,
        "thresholds":  {"low": "₹20k+ round 5k", "medium": "₹50k+ round 10k"},
    },
    {
        "name":        "keyword_match",
        "label":       "Suspicious Keywords",
        "description": "Description or merchant contains known fraud-related keywords.",
        "weight":      0.25,
        "thresholds":  {"medium": "1 match", "high": "2+ matches", "critical": "advance fee"},
    },
    {
        "name":        "merchant_mismatch",
        "label":       "Merchant Amount Mismatch",
        "description": "Amount is inconsistent with this merchant's normal charge range.",
        "weight":      0.15,
        "thresholds":  {"medium": "z ≥ 2.5", "high": "z ≥ 3.5"},
    },
    {
        "name":        "category_anomaly",
        "label":       "Category Anomaly",
        "description": "Single transaction exceeds 3× your monthly average for this category.",
        "weight":      0.05,
        "thresholds":  {"medium": "3× monthly avg"},
    },
    {
        "name":        "duplicate_attempt",
        "label":       "Duplicate Transaction",
        "description": "Near-identical transaction appeared twice within 24 hours.",
        "weight":      0.20,
        "thresholds":  {"high": "1 duplicate", "critical": "2+ duplicates"},
    },
    {
        "name":        "foreign_pattern",
        "label":       "Foreign Transaction Pattern",
        "description": "Description contains foreign currency or international transaction indicators.",
        "weight":      0.12,
        "thresholds":  {"medium": "1 indicator", "high": "2+ indicators"},
    },
]


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _get_transactions(user_id: int, db: AsyncSession) -> list[Transaction]:
    result = await db.execute(
        select(Transaction).where(Transaction.user_id == user_id)
    )
    return result.scalars().all()


def _result_to_dict(r) -> dict:
    return {
        "transaction_id":  r.transaction_id,
        "date":            r.date,
        "amount":          r.amount,
        "merchant":        r.merchant,
        "composite_score": r.composite_score,
        "rule_score":      r.rule_score,
        "ml_score":        r.ml_score,
        "ml_available":    r.ml_available,
        "risk_level":      r.risk_level,
        "is_flagged":      r.is_flagged,
        "confidence":      r.confidence,
        "triggered_signals": r.triggered_signals,
        "primary_reason":  r.primary_reason,
        "all_evidence":    r.all_evidence,
        "signals": [
            {
                "name":      s.name,
                "triggered": s.triggered,
                "weight":    s.weight,
                "severity":  s.severity,
                "evidence":  s.evidence,
            }
            for s in r.signals
        ],
    }


# ════════════════════════════════════════════════════════════════════════════
# ROUTES
# ════════════════════════════════════════════════════════════════════════════

@router.get("/scan")
async def fraud_scan(
    min_risk:     str  = Query("low", description="Minimum risk level to include in results (none/low/medium/high/critical)"),
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Run the full fraud detection engine over all transactions.

    Returns a complete portfolio report with:
    - Risk distribution (critical / high / medium / low)
    - Top 10 flagged transactions with evidence
    - Signal frequency breakdown (which detectors fired most)
    - Monthly risk trend
    - Chart-ready JSON for the fraud dashboard tab
    - Recommendations based on detected patterns
    """
    RISK_ORDER = {"none": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
    min_level  = RISK_ORDER.get(min_risk.lower(), 1)

    txns    = await _get_transactions(current_user.id, db)
    results = score_batch(txns)
    report  = build_report(results)

    # Filter results to requested risk level
    filtered = [r for r in results if RISK_ORDER.get(r.risk_level, 0) >= min_level]

    return {
        "portfolio": {
            "total_scored":    report.total_scored,
            "flagged_count":   report.flagged_count,
            "critical_count":  report.critical_count,
            "high_count":      report.high_count,
            "medium_count":    report.medium_count,
            "low_count":       report.low_count,
            "flagged_amount":  report.flagged_amount,
            "critical_amount": report.critical_amount,
            "risk_summary":    report.risk_summary,
            "recommendations": report.recommendations,
        },
        "top_flagged":     report.top_flagged,
        "top_signals":     report.top_signals,
        "monthly_risk":    report.monthly_risk,
        "charts":          report.charts,
        "results": [_result_to_dict(r) for r in filtered],
        "ml_available":    any(r.ml_available for r in results),
        "scored_at":       datetime.now(timezone.utc).isoformat(),
    }


@router.get("/flagged")
async def get_flagged_transactions(
    risk_level:   str = Query("medium", description="Minimum risk level: medium/high/critical"),
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Return only flagged transactions at or above the given risk level.
    Default: medium and above.
    """
    RISK_ORDER = {"none": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
    threshold  = RISK_ORDER.get(risk_level.lower(), 2)

    txns    = await _get_transactions(current_user.id, db)
    results = score_batch(txns)
    flagged = [
        r for r in results
        if RISK_ORDER.get(r.risk_level, 0) >= threshold
    ]
    flagged.sort(key=lambda r: -r.composite_score)

    return {
        "flagged":       [_result_to_dict(r) for r in flagged],
        "total":         len(flagged),
        "risk_level_filter": risk_level,
        "amounts": {
            "total":    round(sum(r.amount for r in flagged), 2),
            "critical": round(sum(r.amount for r in flagged if r.risk_level == "critical"), 2),
        },
    }


@router.get("/transaction/{txn_id}")
async def score_transaction(
    txn_id:       int,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Score a single transaction with full signal breakdown.
    Also returns context statistics (user's personal mean, merchant history).
    """
    result = await db.execute(
        select(Transaction).where(
            and_(Transaction.id == txn_id, Transaction.user_id == current_user.id)
        )
    )
    txn = result.scalar_one_or_none()
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found.")

    all_txns = await _get_transactions(current_user.id, db)
    ctx      = build_user_context(all_txns)
    iforest  = IsolationForestModel().fit(all_txns, ctx)
    scored   = score_single(txn, ctx, iforest)

    return {
        "result":  _result_to_dict(scored),
        "context": {
            "personal_mean":    round(ctx.mean_amount, 2),
            "personal_std":     round(ctx.std_amount,  2),
            "known_merchants":  len(ctx.known_merchants),
            "total_history":    len(ctx.all_debits),
        },
    }


@router.post("/rescan/{txn_id}", response_model=MessageResponse)
async def rescan_and_update(
    txn_id:       int,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Re-score a single transaction and persist the new fraud_score,
    is_flagged, and fraud_flags fields back to the database.
    """
    result = await db.execute(
        select(Transaction).where(
            and_(Transaction.id == txn_id, Transaction.user_id == current_user.id)
        )
    )
    txn = result.scalar_one_or_none()
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction not found.")

    all_txns = await _get_transactions(current_user.id, db)
    ctx      = build_user_context(all_txns)
    iforest  = IsolationForestModel().fit(all_txns, ctx)
    scored   = score_single(txn, ctx, iforest)

    # Persist to DB
    txn.fraud_score = scored.composite_score
    txn.is_flagged  = scored.is_flagged
    txn.fraud_flags = scored.flags_json
    await db.flush()

    return MessageResponse(
        message=f"Transaction {txn_id} rescored: {scored.risk_level} risk "
                f"(score {scored.composite_score:.3f})."
    )


@router.post("/scan-all", response_model=MessageResponse)
async def scan_all_and_update(
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Re-score ALL transactions for the current user and write fraud_score,
    is_flagged, and fraud_flags back to the database.

    This is the main sync operation — call after uploading new transactions
    or when you want to refresh all fraud scores.
    """
    all_txns = await _get_transactions(current_user.id, db)
    if not all_txns:
        return MessageResponse(message="No transactions to scan.")

    results  = score_batch(all_txns)
    result_map = {r.transaction_id: r for r in results if r.transaction_id}

    updated  = 0
    flagged  = 0
    for txn in all_txns:
        scored = result_map.get(txn.id)
        if scored is None:
            continue
        txn.fraud_score = scored.composite_score
        txn.is_flagged  = scored.is_flagged
        txn.fraud_flags = scored.flags_json
        updated += 1
        if scored.is_flagged:
            flagged += 1

    await db.flush()
    return MessageResponse(
        message=f"Scanned {updated} transactions. "
                f"{flagged} flagged as potentially suspicious."
    )


@router.get("/summary")
async def fraud_summary(
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Lightweight fraud summary — just counts and the top 3 flagged transactions.
    Fast response for dashboard header cards.
    """
    txns    = await _get_transactions(current_user.id, db)
    results = score_batch(txns)
    report  = build_report(results)

    return {
        "total_scored":   report.total_scored,
        "flagged_count":  report.flagged_count,
        "critical_count": report.critical_count,
        "high_count":     report.high_count,
        "flagged_amount": report.flagged_amount,
        "risk_summary":   report.risk_summary,
        "top_3_flagged":  report.top_flagged[:3],
        "ml_available":   any(r.ml_available for r in results),
    }


@router.get("/charts")
async def get_all_charts(
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    All fraud dashboard chart payloads:
    - `risk_donut`      — donut chart of risk level distribution
    - `score_histogram` — histogram of fraud scores (0–100%)
    - `signal_bar`      — bar chart of most-triggered signals
    - `monthly_trend`   — line chart of flagged transactions per month
    """
    txns    = await _get_transactions(current_user.id, db)
    results = score_batch(txns)
    report  = build_report(results)
    return report.charts


@router.get("/charts/{chart_name}")
async def get_single_chart(
    chart_name:   str,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """Single fraud chart by name."""
    if chart_name not in CHART_NAMES:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown chart: {chart_name!r}. Available: {CHART_NAMES}",
        )
    txns    = await _get_transactions(current_user.id, db)
    results = score_batch(txns)
    report  = build_report(results)
    chart   = report.charts.get(chart_name)
    if chart is None:
        raise HTTPException(status_code=404, detail=f"Chart {chart_name!r} not available.")
    return {chart_name: chart}


@router.get("/signals")
async def list_signals(
    _: User = Depends(get_current_user),
):
    """
    Documentation for all 10 fraud detection signals.
    Returns name, description, weight, and severity thresholds.
    """
    return {"signals": SIGNAL_DOCS, "total": len(SIGNAL_DOCS)}


@router.get("/settings")
async def get_detection_settings(
    _: User = Depends(get_current_user),
):
    """
    Current fraud detection configuration:
    thresholds, flag criteria, and ML model status.
    """
    try:
        import sklearn
        sklearn_available = True
    except ImportError:
        sklearn_available = False

    return {
        "flag_threshold":       0.50,
        "risk_levels": {
            "none":     "0.00–0.20",
            "low":      "0.20–0.40",
            "medium":   "0.40–0.60",
            "high":     "0.60–0.80",
            "critical": "0.80–1.00",
        },
        "ml_model": {
            "type":             "IsolationForest",
            "available":        sklearn_available,
            "min_samples":      30,
            "contamination":    0.05,
            "rule_weight":      0.65,
            "ml_weight":        0.35,
        },
        "signals":              len(SIGNAL_DOCS),
        "velocity_window_min":  30,
        "odd_hour_window":      "00:00–05:59 UTC",
    }
