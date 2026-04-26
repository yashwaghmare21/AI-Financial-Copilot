"""
services/health_engine/dimensions.py

Each dimension is an isolated, testable function that:
  - Accepts raw financial metrics
  - Returns a DimensionResult (raw_score, max_score, ratio, signals)

The 8 dimensions and their weights
────────────────────────────────────
  1. Savings Rate          20 pts  — (income − spend) / income
  2. Emergency Readiness    15 pts  — months of expenses coverable by net balance
  3. Subscription Burden   15 pts  — subscriptions as % of income
  4. Spending Volatility   12 pts  — CV of daily spend (lower = more predictable)
  5. Debt & Bills Load     12 pts  — bills/EMIs as % of income
  6. Income Stability      10 pts  — consistency of credit amounts
  7. Discretionary Control  8 pts  — lifestyle/entertainment as % of total spend
  8. Budget Adherence       8 pts  — actual vs. expected spend ratio (requires goal)

Total: 100 pts
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional


# ── Dimension result ──────────────────────────────────────────────────────────

@dataclass
class DimensionResult:
    name:        str           # human-readable label
    key:         str           # snake_case identifier
    raw_score:   float         # points earned
    max_score:   float         # maximum possible points
    ratio:       float         # raw_score / max_score  (0–1)
    value:       float         # the underlying metric value (e.g. 0.23 = 23%)
    value_label: str           # formatted for display (e.g. "23%")
    grade:       str           # A / B / C / D / F  for this dimension
    status:      str           # "excellent" | "good" | "fair" | "poor" | "critical"
    signals:     list[str] = field(default_factory=list)  # brief diagnostic messages
    benchmark:   Optional[float] = None    # peer median for comparison


# ── Grade helper ──────────────────────────────────────────────────────────────

def _grade(ratio: float) -> str:
    if ratio >= 0.85: return "A"
    if ratio >= 0.70: return "B"
    if ratio >= 0.55: return "C"
    if ratio >= 0.40: return "D"
    return "F"


def _status(ratio: float) -> str:
    if ratio >= 0.85: return "excellent"
    if ratio >= 0.70: return "good"
    if ratio >= 0.55: return "fair"
    if ratio >= 0.35: return "poor"
    return "critical"


# ═══════════════════════════════════════════════════════════════════════════
# 1. SAVINGS RATE  (20 pts)
# ═══════════════════════════════════════════════════════════════════════════

SAVINGS_BENCHMARKS = {
    # min_savings_ratio → description
    0.30: "Top saver (30%+)",
    0.20: "Healthy saver (20–30%)",
    0.10: "Minimal saver (10–20%)",
    0.00: "Not saving (<10%)",
}


def score_savings_rate(
    total_income:  float,
    total_spend:   float,
    monthly_income: float = 0.0,
    max_pts:       float = 20.0,
) -> DimensionResult:
    """
    Points scale:
      savings_ratio >= 0.30 → 20 pts
      savings_ratio >= 0.20 → 16 pts
      savings_ratio >= 0.10 → 11 pts
      savings_ratio >= 0.05 →  6 pts
      savings_ratio < 0.05  →  0 pts
    """
    eff_income    = max(monthly_income, total_income, 1.0)
    savings       = max(0.0, eff_income - total_spend)
    savings_ratio = savings / eff_income

    if savings_ratio >= 0.30:
        raw = max_pts
    elif savings_ratio >= 0.20:
        raw = max_pts * 0.80
    elif savings_ratio >= 0.10:
        raw = max_pts * 0.55
    elif savings_ratio >= 0.05:
        raw = max_pts * 0.30
    else:
        raw = 0.0

    signals = []
    if savings_ratio < 0.05:
        signals.append("You are spending more than you earn. Immediate action needed.")
    elif savings_ratio < 0.10:
        signals.append(f"Saving only {savings_ratio*100:.1f}% of income. Target at least 10%.")
    elif savings_ratio < 0.20:
        signals.append(f"Saving {savings_ratio*100:.1f}%. Push toward 20% for financial security.")
    else:
        signals.append(f"Saving {savings_ratio*100:.1f}% of income. Excellent discipline.")

    ratio = round(raw / max_pts, 3)
    return DimensionResult(
        name        = "Savings Rate",
        key         = "savings_rate",
        raw_score   = round(raw, 2),
        max_score   = max_pts,
        ratio       = ratio,
        value       = round(savings_ratio, 4),
        value_label = f"{savings_ratio*100:.1f}%",
        grade       = _grade(ratio),
        status      = _status(ratio),
        signals     = signals,
        benchmark   = 0.20,   # recommended 20% savings rate
    )


# ═══════════════════════════════════════════════════════════════════════════
# 2. EMERGENCY READINESS  (15 pts)
# ═══════════════════════════════════════════════════════════════════════════

def score_emergency_readiness(
    net_balance:     float,
    avg_monthly_spend: float,
    max_pts:         float = 15.0,
) -> DimensionResult:
    """
    Measures how many months of expenses the current net balance covers.
      >= 6 months → 15 pts  (full emergency fund)
      >= 3 months → 11 pts
      >= 1 month  →  6 pts
      >= 0 weeks  →  2 pts
      negative    →  0 pts
    """
    avg_spend = max(avg_monthly_spend, 1.0)
    months    = max(0.0, net_balance / avg_spend)

    if months >= 6.0:
        raw = max_pts
    elif months >= 3.0:
        raw = max_pts * 0.73
    elif months >= 1.0:
        raw = max_pts * 0.40
    elif months > 0:
        raw = max_pts * 0.13
    else:
        raw = 0.0

    signals = []
    if months < 0:
        signals.append("Negative balance. Spending exceeds earnings — review immediately.")
    elif months < 1:
        signals.append(f"Only {months*30:.0f} days of expenses covered. Build emergency savings.")
    elif months < 3:
        signals.append(f"{months:.1f} months covered. Target 3–6 months for security.")
    elif months < 6:
        signals.append(f"{months:.1f} months covered. Almost at the recommended 6-month fund.")
    else:
        signals.append(f"Emergency fund covers {months:.1f} months. Excellent resilience.")

    ratio = round(raw / max_pts, 3)
    return DimensionResult(
        name        = "Emergency Readiness",
        key         = "emergency_readiness",
        raw_score   = round(raw, 2),
        max_score   = max_pts,
        ratio       = ratio,
        value       = round(months, 2),
        value_label = f"{months:.1f} months",
        grade       = _grade(ratio),
        status      = _status(ratio),
        signals     = signals,
        benchmark   = 3.0,  # 3 months is the minimum recommended
    )


# ═══════════════════════════════════════════════════════════════════════════
# 3. SUBSCRIPTION BURDEN  (15 pts)
# ═══════════════════════════════════════════════════════════════════════════

def score_subscription_burden(
    subscription_total: float,
    effective_income:   float,
    max_pts:            float = 15.0,
) -> DimensionResult:
    """
    Subscriptions as % of income:
      <= 5%  → 15 pts  (comfortable)
      <= 10% → 11 pts  (moderate)
      <= 15% → 6 pts   (heavy)
      <= 25% → 2 pts   (burdensome)
      >  25% → 0 pts   (critical)
    """
    income = max(effective_income, 1.0)
    ratio  = subscription_total / income

    if ratio <= 0.05:
        raw = max_pts
    elif ratio <= 0.10:
        raw = max_pts * 0.73
    elif ratio <= 0.15:
        raw = max_pts * 0.40
    elif ratio <= 0.25:
        raw = max_pts * 0.13
    else:
        raw = 0.0

    signals = []
    if ratio > 0.25:
        signals.append(f"Subscriptions consume {ratio*100:.1f}% of income — critically high. Cancel unused services.")
    elif ratio > 0.15:
        signals.append(f"Subscriptions at {ratio*100:.1f}% of income. Review and cancel what you don't use.")
    elif ratio > 0.10:
        signals.append(f"Subscriptions at {ratio*100:.1f}%. Consider switching some to annual billing.")
    elif ratio > 0.05:
        signals.append(f"Subscriptions at {ratio*100:.1f}%. Reasonable, but room to optimise.")
    else:
        signals.append(f"Subscriptions well managed at {ratio*100:.1f}% of income.")

    score_ratio = round(raw / max_pts, 3)
    return DimensionResult(
        name        = "Subscription Burden",
        key         = "subscription_burden",
        raw_score   = round(raw, 2),
        max_score   = max_pts,
        ratio       = score_ratio,
        value       = round(ratio, 4),
        value_label = f"{ratio*100:.1f}%",
        grade       = _grade(score_ratio),
        status      = _status(score_ratio),
        signals     = signals,
        benchmark   = 0.08,  # 8% is considered healthy
    )


# ═══════════════════════════════════════════════════════════════════════════
# 4. SPENDING VOLATILITY  (12 pts)
# ═══════════════════════════════════════════════════════════════════════════

def score_spending_volatility(
    daily_amounts: list[float],
    max_pts:       float = 12.0,
) -> DimensionResult:
    """
    CV (std / mean) of daily spending:
      CV <= 0.50 → 12 pts  (very consistent)
      CV <= 0.80 → 10 pts  (consistent)
      CV <= 1.20 →  7 pts  (moderate)
      CV <= 1.80 →  4 pts  (volatile)
      CV >  1.80 →  0 pts  (erratic)
    """
    if len(daily_amounts) < 2:
        # Not enough data — assume neutral
        cv  = 0.80
        raw = max_pts * 0.55
    else:
        mean = sum(daily_amounts) / len(daily_amounts)
        std  = statistics.stdev(daily_amounts)
        cv   = std / mean if mean > 0 else 0.0

        if cv <= 0.50:
            raw = max_pts
        elif cv <= 0.80:
            raw = max_pts * 0.83
        elif cv <= 1.20:
            raw = max_pts * 0.58
        elif cv <= 1.80:
            raw = max_pts * 0.33
        else:
            raw = 0.0

    signals = []
    if cv <= 0.50:
        signals.append("Spending is highly consistent. Excellent budget discipline.")
    elif cv <= 0.80:
        signals.append("Spending is reasonably consistent with minor fluctuations.")
    elif cv <= 1.20:
        signals.append("Moderate spending variance. Consider weekly spending limits.")
    elif cv <= 1.80:
        signals.append("Spending varies significantly. Try a monthly budget cap per category.")
    else:
        signals.append("Spending is erratic and unpredictable. A structured budget is strongly recommended.")

    ratio = round(raw / max_pts, 3)
    return DimensionResult(
        name        = "Spending Consistency",
        key         = "spending_volatility",
        raw_score   = round(raw, 2),
        max_score   = max_pts,
        ratio       = ratio,
        value       = round(cv, 4),
        value_label = f"CV {cv:.2f}",
        grade       = _grade(ratio),
        status      = _status(ratio),
        signals     = signals,
        benchmark   = 0.80,  # CV <= 0.80 is considered healthy
    )


# ═══════════════════════════════════════════════════════════════════════════
# 5. DEBT & BILLS LOAD  (12 pts)
# ═══════════════════════════════════════════════════════════════════════════

def score_debt_bills_load(
    bills_total:      float,
    effective_income: float,
    max_pts:          float = 12.0,
) -> DimensionResult:
    """
    Bills/fixed obligations as % of income:
      <= 20% → 12 pts
      <= 30% → 9 pts
      <= 40% → 5 pts
      <= 50% → 2 pts
      >  50% → 0 pts
    """
    income = max(effective_income, 1.0)
    ratio  = bills_total / income

    if ratio <= 0.20:
        raw = max_pts
    elif ratio <= 0.30:
        raw = max_pts * 0.75
    elif ratio <= 0.40:
        raw = max_pts * 0.42
    elif ratio <= 0.50:
        raw = max_pts * 0.17
    else:
        raw = 0.0

    signals = []
    if ratio > 0.50:
        signals.append(f"Fixed bills consume {ratio*100:.1f}% of income — severely limiting. Consider downsizing commitments.")
    elif ratio > 0.40:
        signals.append(f"Bills at {ratio*100:.1f}% of income — very high. Look for cheaper plans or refinancing options.")
    elif ratio > 0.30:
        signals.append(f"Bills at {ratio*100:.1f}% of income. Try negotiating better rates.")
    elif ratio > 0.20:
        signals.append(f"Bills at {ratio*100:.1f}% of income. Manageable, but leave room to build savings.")
    else:
        signals.append(f"Fixed obligations at {ratio*100:.1f}% of income. Healthy and sustainable.")

    score_ratio = round(raw / max_pts, 3)
    return DimensionResult(
        name        = "Debt & Bills Load",
        key         = "debt_bills_load",
        raw_score   = round(raw, 2),
        max_score   = max_pts,
        ratio       = score_ratio,
        value       = round(ratio, 4),
        value_label = f"{ratio*100:.1f}%",
        grade       = _grade(score_ratio),
        status      = _status(score_ratio),
        signals     = signals,
        benchmark   = 0.30,
    )


# ═══════════════════════════════════════════════════════════════════════════
# 6. INCOME STABILITY  (10 pts)
# ═══════════════════════════════════════════════════════════════════════════

def score_income_stability(
    monthly_incomes: list[float],
    max_pts:         float = 10.0,
) -> DimensionResult:
    """
    Consistency of monthly income (CV of credit amounts per month):
      CV = 0        → 10 pts  (perfectly stable, e.g. salaried)
      CV <= 0.10    →  9 pts
      CV <= 0.25    →  7 pts
      CV <= 0.50    →  4 pts
      CV >  0.50    →  1 pt   (highly variable, e.g. freelance)
    """
    if len(monthly_incomes) < 2:
        # Single month — can't assess, give partial score
        cv  = 0.15
        raw = max_pts * 0.70
    else:
        mean = sum(monthly_incomes) / len(monthly_incomes)
        std  = statistics.stdev(monthly_incomes)
        cv   = std / mean if mean > 0 else 0.0

        if cv == 0:
            raw = max_pts
        elif cv <= 0.10:
            raw = max_pts * 0.90
        elif cv <= 0.25:
            raw = max_pts * 0.70
        elif cv <= 0.50:
            raw = max_pts * 0.40
        else:
            raw = max_pts * 0.10

    signals = []
    if cv == 0:
        signals.append("Perfectly stable income stream.")
    elif cv <= 0.10:
        signals.append("Very stable income. Minor month-to-month variation.")
    elif cv <= 0.25:
        signals.append("Moderately stable income. Consider building a buffer for lean months.")
    elif cv <= 0.50:
        signals.append("Variable income. Maintain a 3-month reserve to cover lower-income months.")
    else:
        signals.append("Highly variable income. Prioritise building a 6-month emergency fund.")

    ratio = round(raw / max_pts, 3)
    return DimensionResult(
        name        = "Income Stability",
        key         = "income_stability",
        raw_score   = round(raw, 2),
        max_score   = max_pts,
        ratio       = ratio,
        value       = round(cv, 4),
        value_label = f"CV {cv:.2f}",
        grade       = _grade(ratio),
        status      = _status(ratio),
        signals     = signals,
        benchmark   = 0.10,
    )


# ═══════════════════════════════════════════════════════════════════════════
# 7. DISCRETIONARY CONTROL  (8 pts)
# ═══════════════════════════════════════════════════════════════════════════

def score_discretionary_control(
    lifestyle_spend:  float,    # Entertainment + Shopping + Travel
    total_spend:      float,
    max_pts:          float = 8.0,
) -> DimensionResult:
    """
    Lifestyle / discretionary spending as % of total spend:
      <= 20% → 8 pts   (well controlled)
      <= 30% → 6 pts   (reasonable)
      <= 40% → 4 pts   (moderate)
      <= 55% → 2 pts   (high)
      >  55% → 0 pts   (uncontrolled)
    """
    spend  = max(total_spend, 1.0)
    ratio  = lifestyle_spend / spend

    if ratio <= 0.20:
        raw = max_pts
    elif ratio <= 0.30:
        raw = max_pts * 0.75
    elif ratio <= 0.40:
        raw = max_pts * 0.50
    elif ratio <= 0.55:
        raw = max_pts * 0.25
    else:
        raw = 0.0

    signals = []
    if ratio > 0.55:
        signals.append(f"{ratio*100:.1f}% of spending is discretionary. Significantly cut lifestyle expenses.")
    elif ratio > 0.40:
        signals.append(f"{ratio*100:.1f}% is lifestyle spending. Set a monthly cap for entertainment and shopping.")
    elif ratio > 0.30:
        signals.append(f"{ratio*100:.1f}% is discretionary. Reasonable, but monitor closely.")
    else:
        signals.append(f"Only {ratio*100:.1f}% is discretionary spending. Good control.")

    score_ratio = round(raw / max_pts, 3)
    return DimensionResult(
        name        = "Discretionary Control",
        key         = "discretionary_control",
        raw_score   = round(raw, 2),
        max_score   = max_pts,
        ratio       = score_ratio,
        value       = round(ratio, 4),
        value_label = f"{ratio*100:.1f}%",
        grade       = _grade(score_ratio),
        status      = _status(score_ratio),
        signals     = signals,
        benchmark   = 0.30,
    )


# ═══════════════════════════════════════════════════════════════════════════
# 8. BUDGET ADHERENCE  (8 pts)
# ═══════════════════════════════════════════════════════════════════════════

def score_budget_adherence(
    actual_spend:  float,
    target_spend:  float,    # = income * (1 - savings_goal_ratio)
    max_pts:       float = 8.0,
) -> DimensionResult:
    """
    How close actual spend is to the implied budget (income − savings goal).
    overspend_ratio = actual / target

      <= 0.90 → 8 pts   (under budget — great, but not too far under)
      <= 1.00 → 8 pts   (on budget)
      <= 1.10 → 5 pts   (slightly over)
      <= 1.25 → 2 pts   (over budget)
      >  1.25 → 0 pts   (significantly over budget)
    """
    if target_spend <= 0:
        # No savings goal set — give a neutral score
        ratio = round(8.0 * 0.60 / max_pts, 3)
        return DimensionResult(
            name        = "Budget Adherence",
            key         = "budget_adherence",
            raw_score   = round(max_pts * 0.60, 2),
            max_score   = max_pts,
            ratio       = ratio,
            value       = 0.0,
            value_label = "No goal set",
            grade       = "C",
            status      = "fair",
            signals     = ["Set a savings goal to unlock a personalised budget adherence score."],
            benchmark   = 1.0,
        )

    overspend = actual_spend / max(target_spend, 1.0)

    if overspend <= 1.00:
        raw = max_pts
    elif overspend <= 1.10:
        raw = max_pts * 0.625
    elif overspend <= 1.25:
        raw = max_pts * 0.25
    else:
        raw = 0.0

    signals = []
    if overspend > 1.25:
        pct = (overspend - 1) * 100
        signals.append(f"Spending {pct:.0f}% over budget. Review your largest expense categories.")
    elif overspend > 1.10:
        pct = (overspend - 1) * 100
        signals.append(f"Slightly over budget by {pct:.0f}%. Identify and trim discretionary expenses.")
    elif overspend > 1.00:
        pct = (overspend - 1) * 100
        signals.append(f"Just {pct:.0f}% over budget — close! Small tweaks will bring you on track.")
    else:
        signals.append("Under budget. Excellent adherence to your financial plan.")

    score_ratio = round(raw / max_pts, 3)
    return DimensionResult(
        name        = "Budget Adherence",
        key         = "budget_adherence",
        raw_score   = round(raw, 2),
        max_score   = max_pts,
        ratio       = score_ratio,
        value       = round(overspend, 4),
        value_label = f"{overspend*100:.0f}% of budget",
        grade       = _grade(score_ratio),
        status      = _status(score_ratio),
        signals     = signals,
        benchmark   = 1.0,
    )
