"""
services/insight_engine/generators.py

Eight independent insight generator functions.
Each accepts analytics data and a SpendingProfile and returns list[InsightCard].

Generator          Source           What it analyses
─────────────────────────────────────────────────────────────────────────────
spending_ratio     analytics        Total spend vs income ratio
category_deep_dive analytics        Dominant spending categories
month_over_month   analytics        Month-to-month spend change
merchant_patterns  analytics        Top merchants and loyalty signals
savings_nudge      analytics+health Net surplus or deficit
subscription_audit subscriptions    Recurring payment burden
behaviour_pattern  analytics        Day-of-week / time patterns
predictive         predictions      Forward-looking balance alerts
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import datetime, timezone
from typing import Optional

from services.insight_engine.models import (
    InsightCard, SpendingProfile,
    TYPE_WARNING, TYPE_POSITIVE, TYPE_TIP, TYPE_NEUTRAL, TYPE_ALERT,
    TYPE_PREDICTION, TYPE_MILESTONE,
    SEVERITY_LOW, SEVERITY_MEDIUM, SEVERITY_HIGH,
    SOURCE_ANALYTICS, SOURCE_HEALTH, SOURCE_SUBSCRIPTIONS,
    SOURCE_SAVINGS, SOURCE_BEHAVIOUR, SOURCE_PREDICTIONS,
)


# ════════════════════════════════════════════════════════════════════════════
# Generator 1 — Spending Ratio
# ════════════════════════════════════════════════════════════════════════════

def gen_spending_ratio(
    total_spent:  float,
    total_income: float,
    monthly_income: float,
    profile:      SpendingProfile,
) -> list[InsightCard]:
    """
    Insights about how much of income has been spent.
    Generates exactly 1 insight calibrated to the ratio.
    """
    income     = max(monthly_income, total_income, 1.0)
    ratio      = total_spent / income
    spend_pct  = ratio * 100
    saved      = max(0.0, income - total_spent)
    save_pct   = (saved / income) * 100
    fmt        = profile.fmt

    if ratio > 1.0:
        return [InsightCard(
            insight_type = TYPE_WARNING,
            severity     = SEVERITY_HIGH,
            source_module= SOURCE_ANALYTICS,
            priority     = 1,
            title        = "Spending Exceeds Income",
            message      = (
                f"You've spent {fmt(total_spent)} — "
                f"{(ratio - 1) * 100:.1f}% more than your income of {fmt(income)}. "
                "This puts you in a negative balance. Review your largest expense categories immediately."
            ),
            icon         = "🚨",
            metric_key   = "spend_ratio",
            metric_value = round(ratio, 3),
            metric_unit  = "ratio",
            action_label = "Review categories",
            action_url   = "/dashboard/categories",
            dedup_key    = "spending_ratio_over100",
        )]

    if ratio >= 0.90:
        return [InsightCard(
            insight_type = TYPE_WARNING,
            severity     = SEVERITY_HIGH,
            source_module= SOURCE_ANALYTICS,
            priority     = 1,
            title        = "Very High Spending Alert",
            message      = (
                f"You've used {spend_pct:.0f}% of your income. "
                f"Only {fmt(saved)} remains — barely enough for unexpected expenses. "
                "Aim to keep spending below 80% of income."
            ),
            icon         = "⚠️",
            metric_key   = "spend_ratio",
            metric_value = round(ratio, 3),
            action_label = "See spending breakdown",
            action_url   = "/dashboard/categories",
            dedup_key    = "spending_ratio_90+",
        )]

    if ratio >= 0.75:
        return [InsightCard(
            insight_type = TYPE_NEUTRAL,
            severity     = SEVERITY_MEDIUM,
            source_module= SOURCE_ANALYTICS,
            priority     = 3,
            title        = "Spending is Moderate",
            message      = (
                f"You've spent {spend_pct:.0f}% of income, saving {fmt(saved)} ({save_pct:.0f}%). "
                "You're on track, but there's room to improve. "
                "Moving savings to a recurring deposit could grow your money faster."
            ),
            icon         = "📊",
            metric_key   = "spend_ratio",
            metric_value = round(ratio, 3),
            dedup_key    = "spending_ratio_75_90",
        )]

    if ratio < 0.60:
        return [InsightCard(
            insight_type = TYPE_POSITIVE,
            severity     = SEVERITY_LOW,
            source_module= SOURCE_ANALYTICS,
            priority     = 4,
            title        = "Excellent Savings Rate!",
            message      = (
                f"You're saving {save_pct:.0f}% of income — well above the 20% benchmark. "
                f"You've kept {fmt(saved)} this period. "
                "Consider putting the surplus into an index fund or PPF for long-term growth."
            ),
            icon         = "🌟",
            metric_key   = "savings_rate",
            metric_value = round(save_pct / 100, 3),
            metric_unit  = "ratio",
            action_label = "Explore investments",
            action_url   = "/dashboard/savings",
            dedup_key    = "spending_ratio_excellent",
        )]

    # 60–75%: healthy
    return [InsightCard(
        insight_type = TYPE_POSITIVE,
        severity     = SEVERITY_LOW,
        source_module= SOURCE_ANALYTICS,
        priority     = 5,
        title        = "Healthy Spending Balance",
        message      = (
            f"Spending {spend_pct:.0f}% of income and saving {save_pct:.0f}%. "
            f"You're comfortably within the 80% guideline. Keep it up!"
        ),
        icon         = "✅",
        metric_key   = "spend_ratio",
        metric_value = round(ratio, 3),
        dedup_key    = "spending_ratio_healthy",
    )]


# ════════════════════════════════════════════════════════════════════════════
# Generator 2 — Category Deep Dive
# ════════════════════════════════════════════════════════════════════════════

CATEGORY_BENCHMARKS = {
    "Food":          0.15,   # healthy: <= 15% of income
    "Shopping":      0.10,
    "Travel":        0.10,
    "Entertainment": 0.07,
    "Subscriptions": 0.08,
    "Bills":         0.25,
    "Health":        0.10,
    "Education":     0.10,
}

CATEGORY_TIPS = {
    "Food":          "meal prepping and cooking at home",
    "Shopping":      "a 24-hour rule before purchases (wait a day before buying)",
    "Travel":        "booking in advance and using price-alert apps",
    "Entertainment": "consolidating streaming subscriptions",
    "Subscriptions": "auditing and cancelling unused subscriptions",
    "Bills":         "negotiating tariffs and switching to cheaper plans",
}

def gen_category_deep_dive(
    categories: list[dict],   # [{category, total, count, percentage, avg}]
    total_spent: float,
    monthly_income: float,
    profile: SpendingProfile,
) -> list[InsightCard]:
    """
    Generates insights for the top 3 categories:
    - Top category dominance warning if > 30% of spend
    - Benchmark comparison for any category exceeding its healthy limit
    - Positive acknowledgement if all categories are within benchmarks
    """
    insights: list[InsightCard] = []
    income   = max(monthly_income, 1.0)
    fmt      = profile.fmt

    top_cats = sorted(categories, key=lambda c: -c["total"])[:5]

    for rank, cat in enumerate(top_cats):
        cat_name = cat["category"]
        cat_pct  = cat["total"] / max(total_spent, 1) * 100
        inc_pct  = cat["total"] / income * 100
        bench    = CATEGORY_BENCHMARKS.get(cat_name, 0.15) * 100  # as % of income

        # Dominant category (>30% of total spend)
        if rank == 0 and cat_pct > 30:
            saving = cat["total"] * 0.25
            tip    = CATEGORY_TIPS.get(cat_name, "reviewing this category")
            insights.append(InsightCard(
                insight_type = TYPE_TIP,
                severity     = SEVERITY_MEDIUM if cat_pct < 45 else SEVERITY_HIGH,
                source_module= SOURCE_ANALYTICS,
                priority     = 2,
                title        = f"{cat_name} is Your Biggest Expense",
                message      = (
                    f"{cat_name} accounts for {cat_pct:.0f}% of your spending ({fmt(cat['total'])}). "
                    f"Cutting it by 25% through {tip} could save {fmt(saving * 12)} per year."
                ),
                icon         = _cat_icon(cat_name),
                metric_key   = f"category_{cat_name.lower()}_pct",
                metric_value = round(cat_pct, 1),
                metric_unit  = "%",
                action_label = "See transactions",
                action_url   = f"/dashboard/transactions?category={cat_name}",
                dedup_key    = f"cat_dominant_{cat_name}",
            ))

        # Category exceeds benchmark vs income
        elif inc_pct > bench * 1.3:
            over_by = inc_pct - bench
            insights.append(InsightCard(
                insight_type = TYPE_TIP,
                severity     = SEVERITY_LOW,
                source_module= SOURCE_ANALYTICS,
                priority     = 3,
                title        = f"{cat_name} Spending Above Benchmark",
                message      = (
                    f"You're spending {inc_pct:.1f}% of income on {cat_name} "
                    f"(healthy benchmark: ~{bench:.0f}%). "
                    f"That's {fmt(over_by / 100 * income)} above the guideline."
                ),
                icon         = _cat_icon(cat_name),
                metric_key   = f"category_{cat_name.lower()}_income_pct",
                metric_value = round(inc_pct, 1),
                dedup_key    = f"cat_benchmark_{cat_name}",
            ))

            if len(insights) >= 3:
                break

    # All categories within benchmarks
    if not insights:
        insights.append(InsightCard(
            insight_type = TYPE_POSITIVE,
            severity     = SEVERITY_LOW,
            source_module= SOURCE_ANALYTICS,
            priority     = 5,
            title        = "Well-Balanced Spending Mix",
            message      = (
                "Your spending is distributed across categories without any clear overspend. "
                f"Top category: {top_cats[0]['category'] if top_cats else 'N/A'} "
                f"at {top_cats[0]['percentage']:.0f}% of total." if top_cats else ""
            ),
            icon         = "⚖️",
            dedup_key    = "cat_balanced",
        ))

    return insights[:3]


def _cat_icon(category: str) -> str:
    icons = {
        "Food": "🍔", "Shopping": "🛍️", "Travel": "✈️",
        "Bills": "🏠", "Entertainment": "🎬", "Health": "💊",
        "Education": "📚", "Subscriptions": "📱", "Transfers": "💸",
        "Other": "📦",
    }
    return icons.get(category, "💰")


# ════════════════════════════════════════════════════════════════════════════
# Generator 3 — Month-over-Month Trend
# ════════════════════════════════════════════════════════════════════════════

def gen_month_over_month(
    monthly: list[dict],   # [{month, label, total_spent, total_income, net, savings_rate}]
    profile: SpendingProfile,
) -> list[InsightCard]:
    """
    Analyses spending trends across months.
    Detects spikes, sustained increases, improving trends, and streaks.
    """
    insights: list[InsightCard] = []
    fmt = profile.fmt

    if len(monthly) < 2:
        return []

    last  = monthly[-1]
    prev  = monthly[-2]

    last_spent = last["total_spent"]
    prev_spent = prev["total_spent"]

    if prev_spent <= 0:
        return []

    change_pct = (last_spent - prev_spent) / prev_spent * 100

    # Spike: > 20% increase
    if change_pct > 20:
        excess = last_spent - prev_spent
        insights.append(InsightCard(
            insight_type = TYPE_WARNING,
            severity     = SEVERITY_HIGH if change_pct > 40 else SEVERITY_MEDIUM,
            source_module= SOURCE_ANALYTICS,
            priority     = 2,
            title        = f"Spending Up {change_pct:.0f}% vs Last Month",
            message      = (
                f"You spent {fmt(last_spent)} in {last['label']} — "
                f"{fmt(excess)} more than {prev['label']} ({fmt(prev_spent)}). "
                "Review what drove the increase and set a spending cap if needed."
            ),
            icon         = "📈",
            metric_key   = "mom_change_pct",
            metric_value = round(change_pct, 1),
            metric_unit  = "%",
            dedup_key    = f"mom_spike_{last['month']}",
        ))

    # Reduction: < -10% decrease
    elif change_pct < -10:
        saved_extra = prev_spent - last_spent
        insights.append(InsightCard(
            insight_type = TYPE_POSITIVE,
            severity     = SEVERITY_LOW,
            source_module= SOURCE_ANALYTICS,
            priority     = 3,
            title        = f"Spending Down {abs(change_pct):.0f}% — Great Progress!",
            message      = (
                f"You spent {fmt(abs(saved_extra))} less in {last['label']} "
                f"compared to {prev['label']}. "
                "This improvement in spending discipline is worth maintaining."
            ),
            icon         = "📉",
            metric_key   = "mom_change_pct",
            metric_value = round(change_pct, 1),
            dedup_key    = f"mom_reduction_{last['month']}",
        ))

    # Sustained 3-month upward trend
    if len(monthly) >= 3:
        prev2 = monthly[-3]
        if (last_spent > prev_spent > prev2["total_spent"]
                and (last_spent - prev2["total_spent"]) / max(prev2["total_spent"], 1) > 0.15):
            insights.append(InsightCard(
                insight_type = TYPE_WARNING,
                severity     = SEVERITY_MEDIUM,
                source_module= SOURCE_ANALYTICS,
                priority     = 2,
                title        = "3-Month Spending Uptrend",
                message      = (
                    f"Spending has risen 3 months in a row: "
                    f"{fmt(prev2['total_spent'])} → {fmt(prev_spent)} → {fmt(last_spent)}. "
                    "Identify the root cause before it becomes a habit."
                ),
                icon         = "📊",
                dedup_key    = "mom_3month_uptrend",
            ))

    # Best savings month ever
    if len(monthly) >= 3:
        last_net   = last.get("net", 0)
        prev_nets  = [m.get("net", 0) for m in monthly[:-1]]
        if prev_nets and last_net > max(prev_nets):
            insights.append(InsightCard(
                insight_type = TYPE_MILESTONE,
                severity     = SEVERITY_LOW,
                source_module= SOURCE_ANALYTICS,
                priority     = 4,
                title        = "Best Savings Month on Record! 🎉",
                message      = (
                    f"{last['label']} is your best savings month yet — "
                    f"you kept {fmt(last_net)} net. Consider investing the extra."
                ),
                icon         = "🏆",
                dedup_key    = f"mom_best_{last['month']}",
            ))

    return insights[:2]


# ════════════════════════════════════════════════════════════════════════════
# Generator 4 — Merchant Patterns
# ════════════════════════════════════════════════════════════════════════════

def gen_merchant_patterns(
    merchants: list[dict],   # [{merchant, total, count, avg, first_seen, last_seen}]
    total_spent: float,
    profile: SpendingProfile,
) -> list[InsightCard]:
    """
    Analyses merchant-level spending for loyalty patterns, concentration risk,
    and high-frequency merchants.
    """
    insights: list[InsightCard] = []
    fmt = profile.fmt

    if not merchants:
        return []

    top = merchants[:5]

    # Top merchant concentration
    top_merch = top[0]
    if top_merch["total"] / max(total_spent, 1) > 0.25:
        concentration = top_merch["total"] / max(total_spent, 1) * 100
        insights.append(InsightCard(
            insight_type = TYPE_TIP,
            severity     = SEVERITY_LOW,
            source_module= SOURCE_ANALYTICS,
            priority     = 4,
            title        = f"High Spend at {top_merch['merchant']}",
            message      = (
                f"{top_merch['merchant']} accounts for {concentration:.0f}% of your total spend "
                f"({fmt(top_merch['total'])} across {top_merch['count']} transactions). "
                "Check if there's a loyalty reward or cashback programme you should be using."
            ),
            icon         = "🏪",
            metric_key   = "top_merchant_pct",
            metric_value = round(concentration, 1),
            dedup_key    = f"merchant_top_{top_merch['merchant'][:20]}",
        ))

    # High-frequency merchant (> 15 visits) — habitual spending
    for merch in top:
        if merch["count"] >= 15:
            insights.append(InsightCard(
                insight_type = TYPE_NEUTRAL,
                severity     = SEVERITY_LOW,
                source_module= SOURCE_ANALYTICS,
                priority     = 5,
                title        = f"Regular Customer: {merch['merchant']}",
                message      = (
                    f"You've visited {merch['merchant']} {merch['count']} times, "
                    f"spending {fmt(merch['total'])} on average {fmt(merch['avg'])} per visit. "
                    "Consider a membership or loyalty card if one is available."
                ),
                icon         = "🔄",
                dedup_key    = f"merchant_frequent_{merch['merchant'][:20]}",
            ))
            break

    return insights[:2]


# ════════════════════════════════════════════════════════════════════════════
# Generator 5 — Savings Nudge
# ════════════════════════════════════════════════════════════════════════════

SIP_RETURN_RATE = 0.12    # 12% assumed annual return for SIP illustration

def gen_savings_nudge(
    net_balance:  float,
    monthly_income: float,
    avg_monthly_spend: float,
    savings_goal: float,
    profile: SpendingProfile,
) -> list[InsightCard]:
    """
    Generates actionable savings suggestions with specific investment vehicle examples.
    """
    insights: list[InsightCard] = []
    fmt = profile.fmt

    income = max(monthly_income, 1.0)
    monthly_surplus = income - avg_monthly_spend
    savings_rate = max(0.0, monthly_surplus / income)

    # Idle cash opportunity
    if net_balance > 10_000:
        # Show SIP projections
        sip_amount = min(net_balance * 0.5, 50_000)
        # 10-year SIP projection
        monthly_r  = SIP_RETURN_RATE / 12
        n_months   = 120  # 10 years
        if monthly_r > 0:
            fv = sip_amount * (((1 + monthly_r)**n_months - 1) / monthly_r) * (1 + monthly_r)
        else:
            fv = sip_amount * n_months

        insights.append(InsightCard(
            insight_type = TYPE_TIP,
            severity     = SEVERITY_LOW,
            source_module= SOURCE_SAVINGS,
            priority     = 3,
            title        = "Put Your Surplus to Work",
            message      = (
                f"You have {fmt(net_balance)} available. "
                f"Investing {fmt(sip_amount)}/month in an index fund SIP at 12% p.a. "
                f"could grow to {fmt(fv)} in 10 years. "
                "Start with Nifty 50 or Flexi-cap funds."
            ),
            icon         = "📈",
            metric_key   = "net_balance",
            metric_value = round(net_balance, 2),
            action_label = "Start SIP",
            action_url   = "/dashboard/savings/sip",
            dedup_key    = "savings_idle_cash",
        ))

    # Emergency fund gap
    months_covered = net_balance / max(avg_monthly_spend, 1)
    if months_covered < 3:
        needed = avg_monthly_spend * 3 - net_balance
        months_to_build = max(1, int(needed / max(monthly_surplus, 1)))
        insights.append(InsightCard(
            insight_type = TYPE_TIP,
            severity     = SEVERITY_MEDIUM,
            source_module= SOURCE_SAVINGS,
            priority     = 2,
            title        = "Build Your Emergency Fund First",
            message      = (
                f"Your balance covers only {months_covered:.1f} months of expenses. "
                f"A 3-month emergency fund requires {fmt(needed)} more. "
                f"Saving {fmt(monthly_surplus * 0.5)}/month gets you there in ~{months_to_build} months."
            ),
            icon         = "🛡️",
            metric_key   = "emergency_months",
            metric_value = round(months_covered, 2),
            metric_unit  = "months",
            dedup_key    = "savings_emergency_fund",
        ))

    # Savings goal gap
    if savings_goal > 0 and monthly_surplus < savings_goal:
        gap = savings_goal - monthly_surplus
        insights.append(InsightCard(
            insight_type = TYPE_WARNING,
            severity     = SEVERITY_MEDIUM,
            source_module= SOURCE_SAVINGS,
            priority     = 2,
            title        = "Savings Goal Gap Detected",
            message      = (
                f"Your savings goal is {fmt(savings_goal)}/month but you're "
                f"only saving {fmt(max(0, monthly_surplus))}. "
                f"You need to reduce spending by {fmt(gap)} to meet your target."
            ),
            icon         = "🎯",
            metric_key   = "savings_gap",
            metric_value = round(gap, 2),
            dedup_key    = "savings_goal_gap",
        ))

    # Milestone: savings rate above 30%
    if savings_rate >= 0.30:
        insights.append(InsightCard(
            insight_type = TYPE_MILESTONE,
            severity     = SEVERITY_LOW,
            source_module= SOURCE_SAVINGS,
            priority     = 4,
            title        = "Top 20% Saver!",
            message      = (
                f"Saving {savings_rate*100:.0f}% of income puts you in the top 20% of earners. "
                f"At this rate, you're building {fmt(monthly_surplus * 12)} of wealth per year."
            ),
            icon         = "🏅",
            dedup_key    = "savings_milestone_30pct",
        ))

    return insights[:2]


# ════════════════════════════════════════════════════════════════════════════
# Generator 6 — Subscription Audit
# ════════════════════════════════════════════════════════════════════════════

def gen_subscription_audit(
    sub_total:      float,
    sub_count:      int,
    monthly_income: float,
    profile:        SpendingProfile,
) -> list[InsightCard]:
    """
    Generates subscription-specific insights about burden and optimisation opportunities.
    """
    insights: list[InsightCard] = []
    fmt    = profile.fmt
    income = max(monthly_income, 1.0)
    ratio  = sub_total / income

    if sub_total <= 0:
        return []

    annual_cost = sub_total * 12

    # Burden level
    if ratio > 0.15:
        insights.append(InsightCard(
            insight_type = TYPE_WARNING,
            severity     = SEVERITY_HIGH,
            source_module= SOURCE_SUBSCRIPTIONS,
            priority     = 2,
            title        = "Subscription Overload",
            message      = (
                f"{sub_count} subscriptions cost {fmt(sub_total)}/month "
                f"({ratio*100:.1f}% of income) — {fmt(annual_cost)}/year. "
                "Cancel anything you use less than weekly. "
                "Consider pausing seasonal services (e.g. Hotstar during cricket off-season)."
            ),
            icon         = "📺",
            metric_key   = "subscription_pct",
            metric_value = round(ratio, 3),
            action_label = "Review subscriptions",
            action_url   = "/dashboard/subscriptions",
            dedup_key    = "sub_overload",
        ))
    elif ratio > 0.08:
        insights.append(InsightCard(
            insight_type = TYPE_TIP,
            severity     = SEVERITY_MEDIUM,
            source_module= SOURCE_SUBSCRIPTIONS,
            priority     = 3,
            title        = "Optimise Subscription Spending",
            message      = (
                f"Your {sub_count} subscriptions total {fmt(sub_total)}/month. "
                "Switching annual-billed subscriptions typically saves 20–30%. "
                f"That could free up {fmt(sub_total * 0.25)}/month."
            ),
            icon         = "✂️",
            metric_key   = "subscription_monthly",
            metric_value = round(sub_total, 2),
            dedup_key    = "sub_optimise",
        ))

    return insights[:1]


# ════════════════════════════════════════════════════════════════════════════
# Generator 7 — Behaviour Patterns
# ════════════════════════════════════════════════════════════════════════════

def gen_behaviour_patterns(
    day_of_week:   dict[str, float],   # {Monday: avg_spend, ...}
    spending_cv:   float,              # daily spend coefficient of variation
    active_days:   int,
    profile:       SpendingProfile,
) -> list[InsightCard]:
    """
    Derives behavioural spending patterns and generates habit-based advice.
    """
    insights: list[InsightCard] = []
    fmt = profile.fmt

    # Peak spending day
    if day_of_week:
        peak_day = max(day_of_week, key=day_of_week.get)
        peak_amt = day_of_week[peak_day]
        avg_amt  = sum(day_of_week.values()) / len(day_of_week)

        if peak_amt > avg_amt * 1.5 and peak_amt > 500:
            insights.append(InsightCard(
                insight_type = TYPE_TIP,
                severity     = SEVERITY_LOW,
                source_module= SOURCE_BEHAVIOUR,
                priority     = 4,
                title        = f"You Spend Most on {peak_day}s",
                message      = (
                    f"Average spending on {peak_day}s ({fmt(peak_amt)}) "
                    f"is {(peak_amt / avg_amt - 1) * 100:.0f}% higher than your daily average ({fmt(avg_amt)}). "
                    f"Planning your week in advance can reduce impulse purchases."
                ),
                icon         = "📅",
                metric_key   = "peak_day_spend",
                metric_value = round(peak_amt, 2),
                dedup_key    = f"behaviour_peak_{peak_day}",
            ))

    # High volatility
    if spending_cv > 1.5:
        insights.append(InsightCard(
            insight_type = TYPE_TIP,
            severity     = SEVERITY_MEDIUM,
            source_module= SOURCE_BEHAVIOUR,
            priority     = 3,
            title        = "Inconsistent Spending Pattern",
            message      = (
                f"Your daily spending is highly erratic (CV: {spending_cv:.1f}). "
                "Wild swings make budgeting hard. "
                "Try the envelope method: allocate a fixed weekly cash limit per category."
            ),
            icon         = "📊",
            metric_key   = "spending_cv",
            metric_value = round(spending_cv, 3),
            dedup_key    = "behaviour_high_volatility",
        ))
    elif spending_cv < 0.5 and active_days >= 7:
        insights.append(InsightCard(
            insight_type = TYPE_POSITIVE,
            severity     = SEVERITY_LOW,
            source_module= SOURCE_BEHAVIOUR,
            priority     = 5,
            title        = "Consistent Spending Habits",
            message      = (
                "Your daily spending is remarkably consistent. "
                "This kind of financial discipline is rare and makes planning easy."
            ),
            icon         = "🎯",
            dedup_key    = "behaviour_consistent",
        ))

    return insights[:2]


# ════════════════════════════════════════════════════════════════════════════
# Generator 8 — Predictive (forward-looking)
# ════════════════════════════════════════════════════════════════════════════

def gen_predictive(
    predicted_balance_30d: Optional[float],
    predicted_spend_30d:   Optional[float],
    avg_monthly_spend:     float,
    monthly_income:        float,
    trend_direction:       Optional[str],
    profile:               SpendingProfile,
) -> list[InsightCard]:
    """
    Forward-looking insights based on ML forecast data.
    Only generates insights when forecast data is available.
    """
    insights: list[InsightCard] = []
    fmt    = profile.fmt
    income = max(monthly_income, 1.0)

    if predicted_balance_30d is not None:
        if predicted_balance_30d < 0:
            insights.append(InsightCard(
                insight_type = TYPE_ALERT,
                severity     = SEVERITY_HIGH,
                source_module= SOURCE_PREDICTIONS,
                priority     = 1,
                title        = "Forecast: Account May Go Negative",
                message      = (
                    f"Based on current trends, your balance could reach "
                    f"{fmt(predicted_balance_30d)} in 30 days. "
                    "Take action now: reduce discretionary spending or transfer funds."
                ),
                icon         = "🔴",
                metric_key   = "predicted_balance_30d",
                metric_value = round(predicted_balance_30d, 2),
                action_label = "View forecast",
                action_url   = "/dashboard/predictions",
                dedup_key    = "predict_negative_balance",
            ))
        elif predicted_balance_30d < avg_monthly_spend * 0.5:
            insights.append(InsightCard(
                insight_type = TYPE_WARNING,
                severity     = SEVERITY_MEDIUM,
                source_module= SOURCE_PREDICTIONS,
                priority     = 2,
                title        = "Low Balance Forecast",
                message      = (
                    f"Forecast shows your balance reaching {fmt(predicted_balance_30d)} "
                    "in 30 days — less than half your monthly spend. "
                    "Tighten spending or ensure your next salary arrives on time."
                ),
                icon         = "⚠️",
                metric_key   = "predicted_balance_30d",
                metric_value = round(predicted_balance_30d, 2),
                dedup_key    = "predict_low_balance",
            ))

    if predicted_spend_30d is not None:
        spend_diff = predicted_spend_30d - avg_monthly_spend
        if spend_diff > avg_monthly_spend * 0.20:
            insights.append(InsightCard(
                insight_type = TYPE_WARNING,
                severity     = SEVERITY_MEDIUM,
                source_module= SOURCE_PREDICTIONS,
                priority     = 3,
                title        = "Higher-Than-Usual Month Ahead",
                message      = (
                    f"The model predicts {fmt(predicted_spend_30d)} in spending next month — "
                    f"{fmt(spend_diff)} above your average. "
                    "Check if you have any large scheduled expenses (insurance, rent increase, etc.)."
                ),
                icon         = "🔮",
                metric_key   = "predicted_spend_30d",
                metric_value = round(predicted_spend_30d, 2),
                dedup_key    = "predict_high_spend",
            ))

    return insights[:2]
