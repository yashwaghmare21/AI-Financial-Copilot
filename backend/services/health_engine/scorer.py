"""
services/health_engine/scorer.py

HealthScorer takes a list[Transaction] + user profile and produces a
full HealthReport with:
  - Composite 0–100 score
  - Per-dimension breakdowns with grades
  - Benchmarks vs. peer profile
  - Actionable improvement roadmap (prioritised by impact)
  - Historical trend data (if multiple months available)
  - Chart-ready JSON
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from models.transaction import Transaction, TransactionType, Category
from services.health_engine.dimensions import (
    DimensionResult,
    score_savings_rate,
    score_emergency_readiness,
    score_subscription_burden,
    score_spending_volatility,
    score_debt_bills_load,
    score_income_stability,
    score_discretionary_control,
    score_budget_adherence,
)

LIFESTYLE_CATEGORIES = {Category.ENTERTAINMENT, Category.SHOPPING, Category.TRAVEL}
SUBSCRIPTION_CATEGORIES = {Category.SUBSCRIPTIONS}
BILLS_CATEGORIES = {Category.BILLS}


# ── Data classes ──────────────────────────────────────────────────────────────

@dataclass
class ImprovementAction:
    priority:        int          # 1 = highest impact
    dimension:       str          # which dimension this addresses
    title:           str
    description:     str
    potential_gain:  float        # estimated extra score points if acted on
    effort:          str          # "quick" | "medium" | "long-term"
    icon:            str          # emoji


@dataclass
class MonthlyHealthSnapshot:
    month:        str     # "2024-01"
    label:        str     # "Jan 2024"
    score:        int
    grade:        str
    total_spent:  float
    total_income: float
    savings_rate: float


@dataclass
class HealthReport:
    # ── Core score ────────────────────────────────────────────────────────
    score:       int         # 0–100 composite
    grade:       str         # A / B / C / D / F
    status:      str         # "excellent" | "good" | "fair" | "poor" | "critical"
    percentile:  int         # estimated peer percentile (heuristic)

    # ── Dimension breakdown ───────────────────────────────────────────────
    dimensions:  list[DimensionResult]
    strongest:   str         # dimension key with highest ratio
    weakest:     str         # dimension key with lowest ratio

    # ── Top-level metrics ─────────────────────────────────────────────────
    total_spent:        float
    total_income:       float
    net_balance:        float
    savings_amount:     float
    avg_monthly_spend:  float
    effective_income:   float

    # ── Improvement roadmap ───────────────────────────────────────────────
    improvement_actions: list[ImprovementAction]

    # ── Monthly trend ─────────────────────────────────────────────────────
    monthly_trend: list[MonthlyHealthSnapshot]

    # ── Chart-ready JSON ──────────────────────────────────────────────────
    charts: dict

    # ── Metadata ──────────────────────────────────────────────────────────
    computed_at:     datetime
    data_quality:    str         # "high" | "medium" | "low"
    months_of_data:  int
    transaction_count: int


# ── Scorer ────────────────────────────────────────────────────────────────────

class HealthScorer:
    """
    Main entry point for computing the financial health score.

    Usage:
        scorer = HealthScorer(transactions, monthly_income=85000)
        report = scorer.compute()
    """

    def __init__(
        self,
        transactions:   list[Transaction],
        monthly_income: float = 0.0,
        savings_goal:   float = 0.0,     # target monthly savings amount
        currency:       str   = "INR",
    ):
        self._txns          = transactions
        self.monthly_income = monthly_income
        self.savings_goal   = savings_goal
        self.currency       = currency

    def compute(self) -> HealthReport:
        txns     = self._txns
        debits   = [t for t in txns if t.transaction_type == TransactionType.DEBIT]
        credits  = [t for t in txns if t.transaction_type == TransactionType.CREDIT]

        total_spent  = sum(t.amount for t in debits)
        total_income = sum(t.amount for t in credits)
        eff_income   = max(self.monthly_income, total_income, 1.0)
        net_balance  = total_income - total_spent
        savings_amt  = max(0.0, eff_income - total_spent)

        # ── Average monthly spend ─────────────────────────────────────────
        monthly_spend = self._monthly_spend(debits)
        avg_monthly   = (
            sum(monthly_spend.values()) / len(monthly_spend)
            if monthly_spend else total_spent
        )

        # ── Category totals ───────────────────────────────────────────────
        sub_total       = self._cat_total(debits, SUBSCRIPTION_CATEGORIES)
        bills_total     = self._cat_total(debits, BILLS_CATEGORIES)
        lifestyle_total = self._cat_total(debits, LIFESTYLE_CATEGORIES)

        # ── Daily spend for volatility ────────────────────────────────────
        daily = self._daily_spend(debits)
        daily_values = list(daily.values())

        # ── Monthly income list for stability ─────────────────────────────
        monthly_incomes = self._monthly_income_list(credits)

        # ── Budget target ─────────────────────────────────────────────────
        # If savings_goal is set (in currency units), compute target spend
        if self.savings_goal > 0 and eff_income > 0:
            target_spend = eff_income - self.savings_goal
        elif eff_income > 0:
            target_spend = eff_income * 0.80   # default: spend at most 80%
        else:
            target_spend = 0.0

        # ── Score all 8 dimensions ────────────────────────────────────────
        dimensions = [
            score_savings_rate(total_income, total_spent, self.monthly_income),
            score_emergency_readiness(net_balance, avg_monthly),
            score_subscription_burden(sub_total, eff_income),
            score_spending_volatility(daily_values),
            score_debt_bills_load(bills_total, eff_income),
            score_income_stability(monthly_incomes),
            score_discretionary_control(lifestyle_total, total_spent),
            score_budget_adherence(total_spent, target_spend),
        ]

        # ── Composite score ───────────────────────────────────────────────
        total_raw = sum(d.raw_score for d in dimensions)
        total_max = sum(d.max_score for d in dimensions)
        score     = int(round(total_raw / total_max * 100))
        score     = max(0, min(100, score))

        grade  = self._grade(score)
        status = self._status(score)

        # ── Strongest / weakest dimensions ───────────────────────────────
        strongest = max(dimensions, key=lambda d: d.ratio).key
        weakest   = min(dimensions, key=lambda d: d.ratio).key

        # ── Improvement roadmap ───────────────────────────────────────────
        actions = self._build_roadmap(dimensions, eff_income, total_spent, score)

        # ── Monthly trend ─────────────────────────────────────────────────
        trend = self._build_monthly_trend(txns)

        # ── Charts ────────────────────────────────────────────────────────
        charts = self._build_charts(dimensions, score, trend)

        # ── Data quality ──────────────────────────────────────────────────
        months_count = len(self._monthly_spend(debits)) or 1
        data_quality = (
            "high"   if months_count >= 3 else
            "medium" if months_count >= 1 else
            "low"
        )

        # ── Peer percentile (heuristic) ───────────────────────────────────
        percentile = self._estimate_percentile(score)

        return HealthReport(
            score               = score,
            grade               = grade,
            status              = status,
            percentile          = percentile,
            dimensions          = dimensions,
            strongest           = strongest,
            weakest             = weakest,
            total_spent         = round(total_spent, 2),
            total_income        = round(total_income, 2),
            net_balance         = round(net_balance, 2),
            savings_amount      = round(savings_amt, 2),
            avg_monthly_spend   = round(avg_monthly, 2),
            effective_income    = round(eff_income, 2),
            improvement_actions = actions,
            monthly_trend       = trend,
            charts              = charts,
            computed_at         = datetime.now(timezone.utc),
            data_quality        = data_quality,
            months_of_data      = months_count,
            transaction_count   = len(txns),
        )

    # ── Helpers ───────────────────────────────────────────────────────────────

    @staticmethod
    def _cat_total(debits: list[Transaction], cats: set) -> float:
        return sum(
            t.amount for t in debits
            if t.category in cats
            or (t.is_subscription if hasattr(t, "is_subscription") and Category.SUBSCRIPTIONS in cats else False)
        )

    @staticmethod
    def _daily_spend(debits: list[Transaction]) -> dict[str, float]:
        daily: dict[str, float] = defaultdict(float)
        for t in debits:
            daily[t.date.strftime("%Y-%m-%d")] += t.amount
        return dict(daily)

    @staticmethod
    def _monthly_spend(debits: list[Transaction]) -> dict[str, float]:
        monthly: dict[str, float] = defaultdict(float)
        for t in debits:
            monthly[t.date.strftime("%Y-%m")] += t.amount
        return dict(monthly)

    @staticmethod
    def _monthly_income_list(credits: list[Transaction]) -> list[float]:
        monthly: dict[str, float] = defaultdict(float)
        for t in credits:
            monthly[t.date.strftime("%Y-%m")] += t.amount
        return list(monthly.values())

    @staticmethod
    def _grade(score: int) -> str:
        if score >= 85: return "A"
        if score >= 70: return "B"
        if score >= 55: return "C"
        if score >= 40: return "D"
        return "F"

    @staticmethod
    def _status(score: int) -> str:
        if score >= 85: return "excellent"
        if score >= 70: return "good"
        if score >= 55: return "fair"
        if score >= 40: return "poor"
        return "critical"

    @staticmethod
    def _estimate_percentile(score: int) -> int:
        """
        Heuristic mapping of score → estimated peer percentile.
        Based on a rough normal distribution of financial health scores.
        """
        if score >= 90: return 95
        if score >= 80: return 85
        if score >= 70: return 70
        if score >= 60: return 55
        if score >= 50: return 40
        if score >= 40: return 25
        if score >= 30: return 15
        return 5

    def _build_roadmap(
        self,
        dimensions:   list[DimensionResult],
        eff_income:   float,
        total_spent:  float,
        score:        int,
    ) -> list[ImprovementAction]:
        """
        Generate prioritised improvement actions.
        Only surfaces actionable items with significant potential gain.
        """
        actions: list[ImprovementAction] = []
        priority = 1

        dim_map = {d.key: d for d in dimensions}

        # ── Savings rate ──────────────────────────────────────────────────
        sr = dim_map.get("savings_rate")
        if sr and sr.value < 0.20:
            gap = sr.max_score - sr.raw_score
            saving_needed = eff_income * 0.20 - (eff_income - total_spent)
            actions.append(ImprovementAction(
                priority        = priority,
                dimension       = "savings_rate",
                title           = "Increase savings to 20% of income",
                description     = (
                    f"You're currently saving {sr.value*100:.1f}% of income. "
                    f"Saving an extra ₹{max(0, saving_needed):,.0f}/month would bring "
                    f"you to the recommended 20% and could add up to {gap:.0f} pts."
                ),
                potential_gain  = round(gap, 1),
                effort          = "medium",
                icon            = "💰",
            ))
            priority += 1

        # ── Emergency fund ────────────────────────────────────────────────
        er = dim_map.get("emergency_readiness")
        if er and er.value < 3.0:
            gap = er.max_score - er.raw_score
            actions.append(ImprovementAction(
                priority        = priority,
                dimension       = "emergency_readiness",
                title           = "Build a 3-month emergency fund",
                description     = (
                    f"Your current net balance covers {er.value:.1f} months of expenses. "
                    "Opening a dedicated emergency savings account could add "
                    f"up to {gap:.0f} pts."
                ),
                potential_gain  = round(gap, 1),
                effort          = "long-term",
                icon            = "🛡️",
            ))
            priority += 1

        # ── Subscriptions ─────────────────────────────────────────────────
        sub = dim_map.get("subscription_burden")
        if sub and sub.value > 0.10:
            gap = sub.max_score - sub.raw_score
            excess_pct = (sub.value - 0.08) * 100
            excess_amt = eff_income * (sub.value - 0.08)
            actions.append(ImprovementAction(
                priority        = priority,
                dimension       = "subscription_burden",
                title           = "Reduce subscription spending",
                description     = (
                    f"Subscriptions are {sub.value*100:.1f}% of income — "
                    f"{excess_pct:.1f}% above the healthy 8% benchmark. "
                    f"Cancelling unused services could save ₹{excess_amt:,.0f}/month "
                    f"and add {gap:.0f} pts."
                ),
                potential_gain  = round(gap, 1),
                effort          = "quick",
                icon            = "✂️",
            ))
            priority += 1

        # ── Spending volatility ───────────────────────────────────────────
        vol = dim_map.get("spending_volatility")
        if vol and vol.value > 1.20:
            gap = vol.max_score - vol.raw_score
            actions.append(ImprovementAction(
                priority        = priority,
                dimension       = "spending_volatility",
                title           = "Establish a consistent weekly budget",
                description     = (
                    f"Your daily spending CV is {vol.value:.2f} — highly irregular. "
                    "Creating category budgets in a budgeting app could stabilise spending "
                    f"and add {gap:.0f} pts."
                ),
                potential_gain  = round(gap, 1),
                effort          = "medium",
                icon            = "📊",
            ))
            priority += 1

        # ── Bills load ────────────────────────────────────────────────────
        db = dim_map.get("debt_bills_load")
        if db and db.value > 0.35:
            gap = db.max_score - db.raw_score
            actions.append(ImprovementAction(
                priority        = priority,
                dimension       = "debt_bills_load",
                title           = "Reduce fixed obligations",
                description     = (
                    f"Bills account for {db.value*100:.1f}% of income. "
                    "Consider refinancing loans, negotiating utility tariffs, "
                    f"or reducing fixed commitments to reclaim {gap:.0f} pts."
                ),
                potential_gain  = round(gap, 1),
                effort          = "long-term",
                icon            = "📉",
            ))
            priority += 1

        # ── Discretionary ─────────────────────────────────────────────────
        disc = dim_map.get("discretionary_control")
        if disc and disc.value > 0.40:
            gap = disc.max_score - disc.raw_score
            actions.append(ImprovementAction(
                priority        = priority,
                dimension       = "discretionary_control",
                title           = "Cut lifestyle spending",
                description     = (
                    f"{disc.value*100:.1f}% of your spending is on entertainment, "
                    "shopping, and travel. Targeting 30% could add "
                    f"up to {gap:.0f} pts."
                ),
                potential_gain  = round(gap, 1),
                effort          = "medium",
                icon            = "🛍️",
            ))
            priority += 1

        # Sort by potential gain descending, re-number priority
        actions.sort(key=lambda a: -a.potential_gain)
        for i, a in enumerate(actions):
            a.priority = i + 1

        return actions[:5]   # return top 5 actions

    def _build_monthly_trend(
        self,
        transactions: list[Transaction],
    ) -> list[MonthlyHealthSnapshot]:
        """Compute a health score for each calendar month of available data."""
        monthly_txns: dict[str, list[Transaction]] = defaultdict(list)
        for t in transactions:
            monthly_txns[t.date.strftime("%Y-%m")].append(t)

        snapshots: list[MonthlyHealthSnapshot] = []
        for month_key in sorted(monthly_txns.keys()):
            txns   = monthly_txns[month_key]
            debits = [t for t in txns if t.transaction_type == TransactionType.DEBIT]
            credits= [t for t in txns if t.transaction_type == TransactionType.CREDIT]
            spent  = sum(t.amount for t in debits)
            income = sum(t.amount for t in credits)
            eff    = max(self.monthly_income, income, 1.0)
            sr     = max(0.0, (eff - spent) / eff)

            # Mini-score using just savings and volatility (fast estimate)
            sr_score   = score_savings_rate(income, spent, self.monthly_income)
            vol_score  = score_spending_volatility(list(self._daily_spend(debits).values()))
            mini_score = int((sr_score.raw_score + vol_score.raw_score) /
                             (sr_score.max_score + vol_score.max_score) * 100)
            mini_score = max(0, min(100, mini_score))

            try:
                dt    = datetime.strptime(month_key, "%Y-%m")
                label = dt.strftime("%b %Y")
            except ValueError:
                label = month_key

            snapshots.append(MonthlyHealthSnapshot(
                month        = month_key,
                label        = label,
                score        = mini_score,
                grade        = self._grade(mini_score),
                total_spent  = round(spent, 2),
                total_income = round(income, 2),
                savings_rate = round(sr * 100, 1),
            ))

        return snapshots

    def _build_charts(
        self,
        dimensions: list[DimensionResult],
        score:      int,
        trend:      list[MonthlyHealthSnapshot],
    ) -> dict:
        """Build all chart-ready JSON payloads."""

        DIMENSION_COLOURS = {
            "savings_rate":          "#22c55e",
            "emergency_readiness":   "#3b82f6",
            "subscription_burden":   "#06b6d4",
            "spending_volatility":   "#f97316",
            "debt_bills_load":       "#ef4444",
            "income_stability":      "#8b5cf6",
            "discretionary_control": "#ec4899",
            "budget_adherence":      "#eab308",
        }

        STATUS_COLOURS = {
            "excellent": "#22c55e",
            "good":      "#84cc16",
            "fair":      "#eab308",
            "poor":      "#f97316",
            "critical":  "#ef4444",
        }

        # ── Radar chart ───────────────────────────────────────────────────
        radar = {
            "type":   "radar",
            "labels": [d.name for d in dimensions],
            "datasets": [{
                "label":           "Your Score",
                "data":            [round(d.ratio * 100, 1) for d in dimensions],
                "backgroundColor": "rgba(34, 197, 94, 0.15)",
                "borderColor":     "#22c55e",
                "borderWidth":     2,
                "pointRadius":     4,
                "pointBackgroundColor": [
                    STATUS_COLOURS.get(d.status, "#64748b") for d in dimensions
                ],
            }, {
                "label":           "Benchmark",
                "data":            [70] * len(dimensions),
                "backgroundColor": "rgba(59, 130, 246, 0.05)",
                "borderColor":     "#3b82f680",
                "borderWidth":     1,
                "borderDash":      [5, 5],
                "pointRadius":     0,
            }],
        }

        # ── Dimension bar chart ───────────────────────────────────────────
        dim_bar = {
            "type":        "bar",
            "orientation": "horizontal",
            "labels":      [d.name for d in dimensions],
            "datasets": [{
                "label":           "Score",
                "data":            [round(d.raw_score, 1) for d in dimensions],
                "backgroundColor": [
                    DIMENSION_COLOURS.get(d.key, "#64748b") for d in dimensions
                ],
                "borderRadius":    4,
                "max":             [d.max_score for d in dimensions],
            }],
            "meta": [
                {
                    "key":         d.key,
                    "score":       round(d.raw_score, 1),
                    "max":         d.max_score,
                    "grade":       d.grade,
                    "status":      d.status,
                    "value_label": d.value_label,
                }
                for d in dimensions
            ],
        }

        # ── Score gauge ───────────────────────────────────────────────────
        gauge = {
            "type":  "gauge",
            "value": score,
            "min":   0,
            "max":   100,
            "zones": [
                {"from": 0,  "to": 40, "color": "#ef4444", "label": "Critical"},
                {"from": 40, "to": 55, "color": "#f97316", "label": "Poor"},
                {"from": 55, "to": 70, "color": "#eab308", "label": "Fair"},
                {"from": 70, "to": 85, "color": "#84cc16", "label": "Good"},
                {"from": 85, "to": 100,"color": "#22c55e", "label": "Excellent"},
            ],
            "needle_color": "#ffffff",
            "label": f"Score: {score}/100",
            "grade": self._grade(score),
            "status": self._status(score),
        }

        # ── Monthly trend line ────────────────────────────────────────────
        trend_line = {
            "type":   "line",
            "labels": [s.label for s in trend],
            "datasets": [
                {
                    "label":           "Health Score",
                    "data":            [s.score for s in trend],
                    "borderColor":     "#22c55e",
                    "backgroundColor": "rgba(34,197,94,0.1)",
                    "fill":            True,
                    "tension":         0.4,
                    "pointRadius":     4,
                },
                {
                    "label":           "Savings Rate %",
                    "data":            [s.savings_rate for s in trend],
                    "borderColor":     "#3b82f6",
                    "fill":            False,
                    "tension":         0.3,
                    "pointRadius":     3,
                    "yAxisID":         "y2",
                },
            ],
        }

        # ── Dimension breakdown table (for summary card) ──────────────────
        dimension_table = [
            {
                "key":         d.key,
                "name":        d.name,
                "score":       round(d.raw_score, 1),
                "max_score":   d.max_score,
                "grade":       d.grade,
                "status":      d.status,
                "value_label": d.value_label,
                "ratio":       d.ratio,
                "signals":     d.signals,
                "benchmark":   d.benchmark,
                "colour":      DIMENSION_COLOURS.get(d.key, "#64748b"),
            }
            for d in dimensions
        ]

        return {
            "radar":           radar,
            "dimension_bar":   dim_bar,
            "gauge":           gauge,
            "trend_line":      trend_line,
            "dimension_table": dimension_table,
        }
