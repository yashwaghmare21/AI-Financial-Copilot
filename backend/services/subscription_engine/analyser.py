"""
services/subscription_engine/analyser.py

Portfolio-level analytics over a set of detected subscriptions:
  - Total monthly / annual cost
  - Spend by category
  - Churn alerts
  - Cost optimisation suggestions
  - Upcoming charges

Exported
────────
  analyse_portfolio(detected, monthly_income) → SubscriptionPortfolio
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

from services.subscription_engine.detector import DetectedSubscription


@dataclass
class UpcomingCharge:
    merchant:      str
    amount:        float
    currency:      str
    days_until:    int
    charge_date:   str
    category:      str
    logo_emoji:    Optional[str]


@dataclass
class CostAlert:
    alert_type:  str      # "high_burden" | "price_increase" | "churn_risk" | "duplicate"
    severity:    str      # "warning" | "info" | "critical"
    title:       str
    message:     str
    merchant:    Optional[str] = None
    amount:      Optional[float] = None


@dataclass
class OptimisationTip:
    tip_type:    str      # "cancel_unused" | "downgrade" | "bundle" | "annual_switch"
    merchant:    str
    title:       str
    message:     str
    saving_per_month: float


@dataclass
class SubscriptionPortfolio:
    # Counts
    total_detected:       int
    active_count:         int
    churned_count:        int
    known_service_count:  int

    # Costs
    total_monthly_cost:   float
    total_annual_cost:    float
    currency:             str

    # Burden
    pct_of_income:        float    # subscriptions as % of monthly income
    income_burden_level:  str      # "low" | "moderate" | "high" | "critical"

    # By category
    category_breakdown:   dict[str, dict]    # {category: {count, monthly_cost, pct}}

    # Upcoming (next 30 days)
    upcoming_charges:     list[UpcomingCharge]
    upcoming_total:       float

    # Alerts & tips
    alerts:               list[CostAlert] = field(default_factory=list)
    optimisation_tips:    list[OptimisationTip] = field(default_factory=list)

    # Chart payloads
    charts:               dict = field(default_factory=dict)


def analyse_portfolio(
    subscriptions: list[DetectedSubscription],
    monthly_income: float = 0.0,
    currency:       str   = "INR",
    upcoming_days:  int   = 30,
) -> SubscriptionPortfolio:
    """
    Build a portfolio-level analysis from a list of detected subscriptions.
    """
    active   = [s for s in subscriptions if not s.churn.is_churned]
    churned  = [s for s in subscriptions if s.churn.is_churned]
    known    = [s for s in subscriptions if s.is_known_service]

    total_monthly = sum(s.monthly_equivalent for s in active)
    total_annual  = total_monthly * 12

    # Burden level
    income = max(monthly_income, 1.0)
    pct_of_income = round(total_monthly / income * 100, 2)
    if pct_of_income < 5:
        burden_level = "low"
    elif pct_of_income < 10:
        burden_level = "moderate"
    elif pct_of_income < 20:
        burden_level = "high"
    else:
        burden_level = "critical"

    # Category breakdown
    cat_totals: dict[str, dict] = defaultdict(lambda: {"count": 0, "monthly_cost": 0.0})
    for s in active:
        cat_totals[s.category]["count"]        += 1
        cat_totals[s.category]["monthly_cost"] += s.monthly_equivalent

    cat_breakdown: dict[str, dict] = {}
    for cat, data in sorted(cat_totals.items(), key=lambda x: -x[1]["monthly_cost"]):
        cat_breakdown[cat] = {
            "count":        data["count"],
            "monthly_cost": round(data["monthly_cost"], 2),
            "pct":          round(data["monthly_cost"] / total_monthly * 100, 1) if total_monthly else 0.0,
        }

    # Upcoming charges
    today = datetime.now(timezone.utc)
    upcoming: list[UpcomingCharge] = []
    for s in active:
        if s.next_billing_date is None or s.days_until_charge is None:
            continue
        if 0 <= s.days_until_charge <= upcoming_days:
            upcoming.append(UpcomingCharge(
                merchant    = s.display_name,
                amount      = s.avg_amount,
                currency    = currency,
                days_until  = s.days_until_charge,
                charge_date = str(s.next_billing_date.date()),
                category    = s.category,
                logo_emoji  = s.logo_emoji,
            ))

    upcoming.sort(key=lambda u: u.days_until)
    upcoming_total = round(sum(u.amount for u in upcoming), 2)

    # Alerts
    alerts: list[CostAlert] = []

    if burden_level in ("high", "critical"):
        alerts.append(CostAlert(
            alert_type = "high_burden",
            severity   = "critical" if burden_level == "critical" else "warning",
            title      = "High Subscription Burden",
            message    = (
                f"Subscriptions consume {pct_of_income:.1f}% of your monthly income "
                f"(₹{total_monthly:,.0f}/month). Consider reviewing unused services."
            ),
        ))

    for s in churned:
        alerts.append(CostAlert(
            alert_type = "churn_risk",
            severity   = "info",
            title      = f"Inactive: {s.display_name}",
            message    = (
                f"{s.display_name} hasn't charged you in {s.churn.days_overdue} days. "
                "It may have been cancelled or failed."
            ),
            merchant   = s.merchant,
            amount     = s.avg_amount,
        ))

    # Price increase alerts (max/min ratio > 1.10)
    for s in active:
        if s.max_amount > s.min_amount * 1.10 and s.occurrence_count >= 3:
            increase = ((s.max_amount - s.min_amount) / s.min_amount) * 100
            alerts.append(CostAlert(
                alert_type = "price_increase",
                severity   = "warning",
                title      = f"Price Increase: {s.display_name}",
                message    = (
                    f"{s.display_name} increased from ₹{s.min_amount:,.0f} "
                    f"to ₹{s.max_amount:,.0f} (+{increase:.0f}%)."
                ),
                merchant   = s.merchant,
                amount     = s.max_amount,
            ))

    # Duplicate category alerts (e.g. multiple streaming services)
    cat_counts = defaultdict(list)
    for s in active:
        cat_counts[s.category].append(s)
    for cat, subs in cat_counts.items():
        if len(subs) >= 3:
            combined = sum(s.monthly_equivalent for s in subs)
            alerts.append(CostAlert(
                alert_type = "duplicate",
                severity   = "info",
                title      = f"Multiple {cat} Subscriptions",
                message    = (
                    f"You have {len(subs)} {cat} subscriptions costing "
                    f"₹{combined:,.0f}/month combined. Consider consolidating."
                ),
            ))

    # Optimisation tips
    tips: list[OptimisationTip] = []

    # Annual vs monthly switch — if monthly, annual is typically 20% cheaper
    for s in active:
        if s.cycle == "monthly" and s.monthly_equivalent > 200:
            annual_saving = s.monthly_equivalent * 0.20
            tips.append(OptimisationTip(
                tip_type         = "annual_switch",
                merchant         = s.merchant,
                title            = f"Save on {s.display_name}",
                message          = (
                    f"Switching {s.display_name} to annual billing could save "
                    f"~₹{annual_saving * 12:,.0f}/year."
                ),
                saving_per_month = round(annual_saving, 2),
            ))

    # Suggest cancelling churned subscriptions still in DB
    for s in churned:
        tips.append(OptimisationTip(
            tip_type         = "cancel_unused",
            merchant         = s.merchant,
            title            = f"Cancel {s.display_name}?",
            message          = (
                f"You haven't been charged by {s.display_name} recently. "
                "If you're not using it, cancel to avoid unexpected charges."
            ),
            saving_per_month = round(s.monthly_equivalent, 2),
        ))

    tips.sort(key=lambda t: -t.saving_per_month)

    # Chart payloads
    charts = _build_charts(active, cat_breakdown, upcoming)

    return SubscriptionPortfolio(
        total_detected      = len(subscriptions),
        active_count        = len(active),
        churned_count       = len(churned),
        known_service_count = len(known),
        total_monthly_cost  = round(total_monthly, 2),
        total_annual_cost   = round(total_annual, 2),
        currency            = currency,
        pct_of_income       = pct_of_income,
        income_burden_level = burden_level,
        category_breakdown  = cat_breakdown,
        upcoming_charges    = upcoming,
        upcoming_total      = upcoming_total,
        alerts              = alerts,
        optimisation_tips   = tips,
        charts              = charts,
    )


def _build_charts(
    active:         list[DetectedSubscription],
    cat_breakdown:  dict[str, dict],
    upcoming:       list[UpcomingCharge],
) -> dict:
    """Build chart-ready JSON payloads for the subscription dashboard tab."""

    # Category donut
    COLOURS = {
        "Entertainment": "#ec4899",
        "Subscriptions": "#06b6d4",
        "Bills":         "#ef4444",
        "Health":        "#22c55e",
        "Education":     "#eab308",
        "Other":         "#94a3b8",
    }

    cat_labels  = list(cat_breakdown.keys())
    cat_data    = [cat_breakdown[c]["monthly_cost"] for c in cat_labels]
    cat_colours = [COLOURS.get(c, "#64748b") for c in cat_labels]

    category_pie = {
        "type":   "pie",
        "labels": cat_labels,
        "datasets": [{
            "data":            cat_data,
            "backgroundColor": cat_colours,
            "borderWidth":     2,
            "borderColor":     "#1e293b",
        }],
        "total": sum(cat_data),
    }

    # Monthly cost bar (per subscription)
    sorted_active = sorted(active, key=lambda s: -s.monthly_equivalent)[:10]
    cost_bar = {
        "type":        "bar",
        "orientation": "horizontal",
        "labels":      [s.display_name for s in sorted_active],
        "datasets": [{
            "label":           "Monthly Cost",
            "data":            [s.monthly_equivalent for s in sorted_active],
            "backgroundColor": [COLOURS.get(s.category, "#64748b") for s in sorted_active],
            "borderRadius":    4,
        }],
    }

    # Upcoming charges timeline
    upcoming_timeline = {
        "type":    "timeline",
        "charges": [
            {
                "merchant":   u.merchant,
                "amount":     u.amount,
                "days_until": u.days_until,
                "date":       u.charge_date,
                "logo":       u.logo_emoji,
            }
            for u in upcoming[:10]
        ],
        "total_upcoming": sum(u.amount for u in upcoming),
    }

    return {
        "category_pie":      category_pie,
        "monthly_cost_bar":  cost_bar,
        "upcoming_timeline": upcoming_timeline,
    }
