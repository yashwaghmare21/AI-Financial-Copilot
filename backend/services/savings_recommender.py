"""
services/savings_recommender.py — Smart saving recommendations and SIP simulation.
"""
from __future__ import annotations
from models.transaction import Transaction, TransactionType
from services.analytics import compute_analytics
from services.subscription_detector import detect_subscriptions


def generate_recommendations(
    transactions: list[Transaction],
    monthly_income: float,
) -> dict:
    """
    Detect idle money and generate actionable saving recommendations.
    """
    analytics = compute_analytics(transactions)
    subs = detect_subscriptions(transactions)
    idle_cash = max(0, analytics.net_balance)

    recommendations = []
    allocation = {}

    # ── Emergency fund ────────────────────────────────────────────────────────
    emergency_target = monthly_income * 6
    emergency_needed = max(0, emergency_target - idle_cash * 0.3)

    if idle_cash > 1000:
        emergency_alloc = min(idle_cash * 0.30, emergency_needed)
        allocation["emergency_fund"] = round(emergency_alloc, 2)
        recommendations.append({
            "type": "emergency_fund",
            "icon": "🛡️",
            "title": "Build Emergency Fund",
            "description": f"Allocate ₹{emergency_alloc:,.0f} toward a 6-month emergency reserve (target: ₹{emergency_target:,.0f}).",
            "amount": round(emergency_alloc, 2),
            "priority": "high",
        })

    # ── Index fund SIP ────────────────────────────────────────────────────────
    sip_amount = min(idle_cash * 0.40, monthly_income * 0.20)
    if sip_amount > 500:
        projected_1yr = _sip_projection(sip_amount, 12, 0.12)
        projected_5yr = _sip_projection(sip_amount, 60, 0.12)
        allocation["index_fund_sip"] = round(sip_amount, 2)
        recommendations.append({
            "type": "sip",
            "icon": "📈",
            "title": "Start Index Fund SIP",
            "description": (
                f"Invest ₹{sip_amount:,.0f}/month in a Nifty 50 index fund. "
                f"Projected value: ₹{projected_1yr:,.0f} in 1 year, ₹{projected_5yr:,.0f} in 5 years (12% CAGR assumed)."
            ),
            "amount": round(sip_amount, 2),
            "priority": "medium",
        })

    # ── Subscription pruning ──────────────────────────────────────────────────
    total_sub_cost = sum(s["monthly_cost"] for s in subs)
    if total_sub_cost > monthly_income * 0.05:
        savings_if_pruned = total_sub_cost * 0.40
        recommendations.append({
            "type": "subscription_pruning",
            "icon": "✂️",
            "title": "Review Subscriptions",
            "description": (
                f"You spend ₹{total_sub_cost:,.0f}/month on {len(subs)} subscriptions. "
                f"Cancelling unused ones could save ~₹{savings_if_pruned:,.0f}/month."
            ),
            "amount": round(savings_if_pruned, 2),
            "priority": "high" if total_sub_cost > monthly_income * 0.10 else "medium",
        })

    # ── Recurring deposit ─────────────────────────────────────────────────────
    rd_amount = min(idle_cash * 0.20, 10000)
    if rd_amount > 500:
        maturity = rd_amount * 12 * (1 + 0.07)
        allocation["recurring_deposit"] = round(rd_amount, 2)
        recommendations.append({
            "type": "recurring_deposit",
            "icon": "🏦",
            "title": "Open a Recurring Deposit",
            "description": (
                f"Put ₹{rd_amount:,.0f}/month in an RD at 7% p.a. "
                f"Estimated maturity after 1 year: ₹{maturity:,.0f}."
            ),
            "amount": round(rd_amount, 2),
            "priority": "low",
        })

    return {
        "idle_cash": round(idle_cash, 2),
        "monthly_income": monthly_income,
        "recommendations": recommendations,
        "suggested_allocation": allocation,
        "total_suggested_savings": round(sum(allocation.values()), 2),
    }


def _sip_projection(monthly: float, months: int, annual_rate: float) -> float:
    """Future value of a monthly SIP using standard compound formula."""
    r = annual_rate / 12
    fv = monthly * (((1 + r) ** months - 1) / r) * (1 + r)
    return round(fv, 2)
