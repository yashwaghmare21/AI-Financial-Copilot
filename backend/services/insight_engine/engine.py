"""
services/insight_engine/engine.py — Insight generation orchestrator.

InsightEngine:
  1. Derives SpendingProfile from transaction data
  2. Runs all 8 generators
  3. Deduplicates (same dedup_key = keep highest priority only)
  4. Ranks by priority, severity, then type
  5. Returns InsightBatch

Public API:
  engine = InsightEngine(transactions, monthly_income, savings_goal)
  batch  = engine.generate()
  batch  = engine.generate(forecast_data=...)  # with ML forecast
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import datetime, timezone
from typing import Optional

from models.transaction import Transaction, TransactionType, Category
from services.insight_engine.models import (
    InsightCard, InsightBatch, SpendingProfile,
    SEVERITY_HIGH, SEVERITY_MEDIUM, SEVERITY_LOW,
    TYPE_WARNING, TYPE_ALERT,
)
from services.insight_engine.generators import (
    gen_spending_ratio,
    gen_category_deep_dive,
    gen_month_over_month,
    gen_merchant_patterns,
    gen_savings_nudge,
    gen_subscription_audit,
    gen_behaviour_patterns,
    gen_predictive,
)


class InsightEngine:
    """
    Orchestrates all insight generators and returns a ranked InsightBatch.

    Usage
    ─────
    engine = InsightEngine(transactions, monthly_income=85000)
    batch  = engine.generate()
    """

    def __init__(
        self,
        transactions:   list[Transaction],
        monthly_income: float = 0.0,
        savings_goal:   float = 0.0,
        currency:       str   = "INR",
    ):
        self._txns          = transactions
        self.monthly_income = monthly_income
        self.savings_goal   = savings_goal
        self.currency       = currency

    def generate(
        self,
        forecast_data: Optional[dict] = None,
        max_insights:  int = 12,
    ) -> InsightBatch:
        """
        Run all generators and return a ranked InsightBatch.

        Parameters
        ──────────
        forecast_data : optional dict from balance_predictor.run_full_forecast()
                        If provided, predictive insights are included.
        max_insights  : cap on total insights returned (default 12)
        """
        profile   = self._build_profile()
        analytics = self._compute_analytics()

        all_cards: list[InsightCard] = []

        # ── Run generators ────────────────────────────────────────────────
        all_cards += gen_spending_ratio(
            analytics["total_spent"],
            analytics["total_income"],
            self.monthly_income,
            profile,
        )
        all_cards += gen_category_deep_dive(
            analytics["categories"],
            analytics["total_spent"],
            self.monthly_income,
            profile,
        )
        all_cards += gen_month_over_month(
            analytics["monthly"],
            profile,
        )
        all_cards += gen_merchant_patterns(
            analytics["merchants"],
            analytics["total_spent"],
            profile,
        )
        all_cards += gen_savings_nudge(
            analytics["net_balance"],
            self.monthly_income,
            analytics["avg_monthly_spend"],
            self.savings_goal,
            profile,
        )
        all_cards += gen_subscription_audit(
            analytics["sub_total"],
            analytics["sub_count"],
            self.monthly_income,
            profile,
        )
        all_cards += gen_behaviour_patterns(
            analytics["day_of_week"],
            analytics["spending_cv"],
            analytics["active_days"],
            profile,
        )

        # Predictive (only if forecast data is available)
        if forecast_data:
            all_cards += gen_predictive(
                predicted_balance_30d = forecast_data.get("predicted_balance_30d"),
                predicted_spend_30d   = forecast_data.get("predicted_spend_30d"),
                avg_monthly_spend     = analytics["avg_monthly_spend"],
                monthly_income        = self.monthly_income,
                trend_direction       = forecast_data.get("trend_direction"),
                profile               = profile,
            )

        # ── Deduplicate ───────────────────────────────────────────────────
        seen_keys: set[str] = set()
        unique: list[InsightCard] = []
        for card in all_cards:
            key = card.dedup_key or f"{card.insight_type}:{card.title[:30]}"
            if key not in seen_keys:
                seen_keys.add(key)
                unique.append(card)

        # ── Rank ──────────────────────────────────────────────────────────
        severity_rank = {SEVERITY_HIGH: 0, SEVERITY_MEDIUM: 1, SEVERITY_LOW: 2}
        type_rank     = {TYPE_WARNING: 0, TYPE_ALERT: 0, "milestone": 1,
                         "positive": 2, "tip": 2, "neutral": 3, "prediction": 2}

        ranked = sorted(
            unique,
            key=lambda c: (
                c.priority,
                severity_rank.get(c.severity, 2),
                type_rank.get(c.insight_type, 3),
            ),
        )

        final = ranked[:max_insights]

        # Data window
        data_window = self._describe_window(analytics)

        return InsightBatch(
            insights     = final,
            generated_at = datetime.now(timezone.utc),
            profile      = profile,
            data_window  = data_window,
        )

    # ── Private helpers ───────────────────────────────────────────────────────

    def _build_profile(self) -> SpendingProfile:
        txns    = self._txns
        debits  = [t for t in txns if t.transaction_type == TransactionType.DEBIT]
        credits = [t for t in txns if t.transaction_type == TransactionType.CREDIT]

        total_spend  = sum(t.amount for t in debits)
        total_income = sum(t.amount for t in credits)
        eff_income   = max(self.monthly_income, total_income, 1.0)
        savings_rate = max(0.0, (eff_income - total_spend) / eff_income)

        # Monthly spend average
        monthly_spend: dict[str, float] = defaultdict(float)
        for t in debits:
            monthly_spend[t.date.strftime("%Y-%m")] += t.amount
        avg_monthly = (
            sum(monthly_spend.values()) / len(monthly_spend)
            if monthly_spend else total_spend
        )

        # Top category
        cat_totals: dict[str, float] = defaultdict(float)
        for t in debits:
            cat = t.category.value if hasattr(t.category, "value") else str(t.category)
            cat_totals[cat] += t.amount
        top_cat = max(cat_totals, key=cat_totals.get) if cat_totals else None

        # Subscriptions
        sub_total = sum(
            t.amount for t in debits
            if t.category == Category.SUBSCRIPTIONS
            or (hasattr(t, "is_subscription") and t.is_subscription)
        )
        sub_pct = sub_total / eff_income

        # Persona
        lifestyle_spend = sum(
            t.amount for t in debits
            if hasattr(t.category, "value") and
            t.category.value in ("Entertainment", "Shopping", "Travel")
        )
        lifestyle_pct = lifestyle_spend / max(total_spend, 1)

        if savings_rate >= 0.30:
            persona = "saver"
        elif lifestyle_pct >= 0.50:
            persona = "lifestyle" if total_spend > eff_income * 0.50 else "impulsive"
        elif savings_rate >= 0.15:
            persona = "balanced"
        else:
            persona = "lifestyle"

        return SpendingProfile(
            persona           = persona,
            savings_rate      = round(savings_rate, 4),
            top_category      = top_cat,
            is_over_budget    = total_spend > eff_income,
            monthly_income    = self.monthly_income,
            avg_monthly_spend = round(avg_monthly, 2),
            months_of_data    = len(monthly_spend),
            has_subscriptions = sub_total > 0,
            subscription_pct  = round(sub_pct, 4),
        )

    def _compute_analytics(self) -> dict:
        txns   = self._txns
        debits = [t for t in txns if t.transaction_type == TransactionType.DEBIT]
        credits= [t for t in txns if t.transaction_type == TransactionType.CREDIT]

        total_spent  = sum(t.amount for t in debits)
        total_income = sum(t.amount for t in credits)

        # Categories
        cat_totals: dict[str, dict] = {}
        for t in debits:
            cat = t.category.value if hasattr(t.category, "value") else str(t.category)
            if cat not in cat_totals:
                cat_totals[cat] = {"total": 0, "count": 0, "amounts": []}
            cat_totals[cat]["total"]  += t.amount
            cat_totals[cat]["count"]  += 1
            cat_totals[cat]["amounts"].append(t.amount)

        categories_out = sorted([
            {
                "category":   cat,
                "total":      round(d["total"], 2),
                "count":      d["count"],
                "avg":        round(d["total"] / d["count"], 2),
                "percentage": round(d["total"] / max(total_spent, 1) * 100, 1),
            }
            for cat, d in cat_totals.items()
        ], key=lambda x: -x["total"])

        # Monthly
        monthly_data: dict[str, dict] = {}
        for t in txns:
            key = t.date.strftime("%Y-%m")
            if key not in monthly_data:
                monthly_data[key] = {"total_spent": 0, "total_income": 0}
            if t.transaction_type == TransactionType.DEBIT:
                monthly_data[key]["total_spent"] += t.amount
            else:
                monthly_data[key]["total_income"] += t.amount

        monthly_out = [
            {
                "month":        m,
                "label":        datetime.strptime(m, "%Y-%m").strftime("%b %Y"),
                "total_spent":  round(d["total_spent"], 2),
                "total_income": round(d["total_income"], 2),
                "net":          round(d["total_income"] - d["total_spent"], 2),
                "savings_rate": round(
                    max(0, (d["total_income"] - d["total_spent"]) / max(d["total_income"], 1)), 3
                ),
            }
            for m, d in sorted(monthly_data.items())
        ]

        # Merchants
        merch_data: dict[str, dict] = {}
        for t in debits:
            if not t.merchant:
                continue
            m = t.merchant.strip()
            if m not in merch_data:
                merch_data[m] = {"total": 0, "count": 0}
            merch_data[m]["total"] += t.amount
            merch_data[m]["count"] += 1

        merchants_out = sorted([
            {
                "merchant": m,
                "total":    round(d["total"], 2),
                "count":    d["count"],
                "avg":      round(d["total"] / d["count"], 2),
            }
            for m, d in merch_data.items()
        ], key=lambda x: -x["total"])[:10]

        # Net balance and average monthly spend
        monthly_spends = [d["total_spent"] for d in monthly_data.values()]
        avg_monthly    = statistics.mean(monthly_spends) if monthly_spends else 0.0
        net_balance    = total_income - total_spent

        # Subscriptions
        sub_total = sum(
            t.amount for t in debits
            if t.category == Category.SUBSCRIPTIONS
            or (hasattr(t, "is_subscription") and t.is_subscription)
        )
        sub_count = sum(
            1 for t in debits
            if t.category == Category.SUBSCRIPTIONS
        )

        # Daily spend for CV and behaviour
        daily_spend: dict[str, float] = defaultdict(float)
        for t in debits:
            daily_spend[t.date.strftime("%Y-%m-%d")] += t.amount
        daily_vals = list(daily_spend.values())
        cv = (
            statistics.stdev(daily_vals) / statistics.mean(daily_vals)
            if len(daily_vals) >= 2 and statistics.mean(daily_vals) > 0
            else 0.0
        )

        # Day-of-week pattern
        dow: dict[str, list[float]] = defaultdict(list)
        DAYS = ["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"]
        for t in debits:
            day_name = DAYS[t.date.weekday()]
            dow[day_name].append(t.amount)
        dow_avg = {
            day: round(statistics.mean(vals), 2)
            for day, vals in dow.items()
        }
        # Fill in zeros for missing days
        for day in DAYS:
            if day not in dow_avg:
                dow_avg[day] = 0.0

        active_days = len({t.date.strftime("%Y-%m-%d") for t in txns})

        return {
            "total_spent":      round(total_spent, 2),
            "total_income":     round(total_income, 2),
            "net_balance":      round(net_balance, 2),
            "avg_monthly_spend":round(avg_monthly, 2),
            "categories":       categories_out,
            "monthly":          monthly_out,
            "merchants":        merchants_out,
            "sub_total":        round(sub_total, 2),
            "sub_count":        sub_count,
            "spending_cv":      round(cv, 4),
            "day_of_week":      dow_avg,
            "active_days":      active_days,
        }

    def _describe_window(self, analytics: dict) -> str:
        months = analytics.get("monthly", [])
        if not months:
            return "No data available"
        if len(months) == 1:
            return months[0]["label"]
        return f"{months[0]['label']} – {months[-1]['label']}"
