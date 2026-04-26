"""
services/analytics_engine/engine.py — Public facade for the analytics system.

AnalyticsEngine is the single entry point used by API routes.
It accepts a list[Transaction] and produces structured analytics results
with chart-ready JSON, period comparison, and all KPI metrics.
"""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from typing import Optional

from models.transaction import Transaction, TransactionType
from services.analytics_engine.aggregator import (
    category_totals,
    daily_spending,
    day_of_week_pattern,
    hour_of_day_pattern,
    merchant_totals,
    monthly_totals,
    spending_streak,
    spending_summary,
    weekly_totals,
)
from services.analytics_engine.charts import (
    cashflow_waterfall,
    category_bar,
    category_pie,
    daily_heatmap,
    day_of_week_bar,
    merchant_bar,
    monthly_stacked_bar,
    monthly_trend_bar,
    savings_gauge,
    weekly_sparkline,
)
from services.analytics_engine.comparator import (
    compare_periods,
    split_by_period,
)


class AnalyticsEngine:
    """
    Facade for the full analytics computation pipeline.

    Usage
    ─────
    engine = AnalyticsEngine(transactions, monthly_income=85000, currency="INR")
    result = engine.compute()                           # all data
    result = engine.compute(date_from=..., date_to=...) # windowed
    charts = engine.chart_data()                        # chart JSONs only
    kpis   = engine.kpi_summary()                       # flat KPI dict
    """

    def __init__(
        self,
        transactions:   list[Transaction],
        monthly_income: float = 0.0,
        currency:       str   = "INR",
    ):
        self._all_txns      = transactions
        self.monthly_income = monthly_income
        self.currency       = currency

    # ── Date filtering ────────────────────────────────────────────────────────

    def _filter(
        self,
        date_from: Optional[datetime],
        date_to:   Optional[datetime],
    ) -> list[Transaction]:
        txns = self._all_txns
        if date_from:
            df = date_from.replace(tzinfo=timezone.utc) if date_from.tzinfo is None else date_from
            txns = [t for t in txns if (
                t.date.replace(tzinfo=timezone.utc) if t.date.tzinfo is None else t.date
            ) >= df]
        if date_to:
            dt = date_to.replace(tzinfo=timezone.utc) if date_to.tzinfo is None else date_to
            txns = [t for t in txns if (
                t.date.replace(tzinfo=timezone.utc) if t.date.tzinfo is None else t.date
            ) <= dt]
        return txns

    # ── Core compute ──────────────────────────────────────────────────────────

    def compute(
        self,
        date_from:      Optional[datetime] = None,
        date_to:        Optional[datetime] = None,
        top_merchants:  int = 10,
        include_charts: bool = True,
        include_comparison: bool = True,
    ) -> dict:
        """
        Full analytics result as a JSON-serialisable dict.

        Structure
        ─────────
        {
          "summary":      { ...KPIs... },
          "categories":   { category: {total, count, avg, pct} },
          "monthly":      [ {month, label, spent, income, net, ...} ],
          "weekly":       [ {week_key, week_start, spent, income} ],
          "merchants":    [ {merchant, total, count, avg, ...} ],
          "daily":        { "YYYY-MM-DD": amount },
          "patterns": {
            "day_of_week": { "Monday": avg, ... },
            "hour_of_day": { 0: total, ... },
            "streak":      { current, longest, last_spend_date },
          },
          "charts":       { ...chart payloads... },
          "comparison":   { ...period deltas... },   # vs previous equivalent period
          "generated_at": "ISO timestamp",
          "currency":     "INR",
          "date_range":   { "from": ..., "to": ... },
        }
        """
        txns = self._filter(date_from, date_to)

        # ── Aggregations ─────────────────────────────────────────────────────
        summary   = spending_summary(txns)
        cats      = category_totals(txns)
        months    = monthly_totals(txns)
        weeks     = weekly_totals(txns)
        merchants = merchant_totals(txns, top_n=top_merchants)
        daily     = daily_spending(txns)
        dow       = day_of_week_pattern(txns)
        hod       = hour_of_day_pattern(txns)
        streak    = spending_streak(txns)

        # ── Serialise categories ──────────────────────────────────────────────
        cats_out = {
            cat: {
                "category":   agg.category,
                "total":      agg.total,
                "count":      agg.count,
                "avg":        agg.avg,
                "min":        agg.min_amount,
                "max":        agg.max_amount,
                "percentage": agg.percentage,
            }
            for cat, agg in sorted(cats.items(), key=lambda x: -x[1].total)
        }

        # ── Serialise monthly ─────────────────────────────────────────────────
        monthly_out = [
            {
                "month":          m.month,
                "label":          m.label,
                "total_spent":    m.total_spent,
                "total_income":   m.total_income,
                "net":            m.net,
                "debit_count":    m.debit_count,
                "credit_count":   m.credit_count,
                "avg_debit":      m.avg_debit,
                "savings_rate":   round(m.savings_rate * 100, 1),
                "category_split": m.category_split,
            }
            for m in sorted(months.values(), key=lambda m: m.month)
        ]

        # ── Serialise weekly ──────────────────────────────────────────────────
        weekly_out = [
            {
                "week_key":     w.week_key,
                "week_start":   w.week_start,
                "total_spent":  w.total_spent,
                "total_income": w.total_income,
                "debit_count":  w.debit_count,
            }
            for w in sorted(weeks.values(), key=lambda w: w.week_key)
        ]

        # ── Serialise merchants ───────────────────────────────────────────────
        merchants_out = [
            {
                "merchant":         m.merchant,
                "total":            m.total,
                "transaction_count":m.transaction_count,
                "avg_amount":       m.avg_amount,
                "first_seen":       m.first_seen,
                "last_seen":        m.last_seen,
                "categories":       m.categories,
            }
            for m in merchants
        ]

        # ── Charts ────────────────────────────────────────────────────────────
        charts_out = {}
        if include_charts:
            cat_list = [a.category for a in sorted(cats.values(), key=lambda a: -a.total)]
            year     = date_from.year if date_from else (datetime.now().year)

            charts_out = {
                "category_pie":    category_pie(cats),
                "category_bar":    category_bar(cats),
                "monthly_trend":   monthly_trend_bar(months),
                "monthly_stacked": monthly_stacked_bar(months, cat_list[:6]),
                "weekly_sparkline":weekly_sparkline(weeks),
                "merchant_bar":    merchant_bar(merchants),
                "day_of_week":     day_of_week_bar(dow),
                "daily_heatmap":   daily_heatmap(daily, year),
                "cashflow":        cashflow_waterfall(months),
                "savings_gauge":   savings_gauge(summary, self.monthly_income),
            }

        # ── Period comparison ─────────────────────────────────────────────────
        comparison_out = {}
        if include_comparison:
            comparison_out = self._build_comparison(txns, date_from, date_to)

        return {
            "summary": {
                "total_spent":           summary.total_spent,
                "total_income":          summary.total_income,
                "net_balance":           summary.net_balance,
                "transaction_count":     summary.transaction_count,
                "debit_count":           summary.debit_count,
                "credit_count":          summary.credit_count,
                "avg_transaction":       summary.avg_transaction,
                "avg_daily_spend":       summary.avg_daily_spend,
                "highest_single_spend":  summary.highest_single_spend,
                "highest_merchant":      summary.highest_merchant,
                "top_category":          summary.top_category,
                "active_days":           summary.active_days,
                "date_range_days":       summary.date_range_days,
                "spend_frequency":       summary.spend_frequency,
                "monthly_income":        self.monthly_income,
                "savings_rate_pct":      round(
                    max(0, (self.monthly_income - summary.total_spent) / max(self.monthly_income, 1)) * 100, 1
                ),
            },
            "categories":  cats_out,
            "monthly":     monthly_out,
            "weekly":      weekly_out,
            "merchants":   merchants_out,
            "daily":       daily,
            "patterns": {
                "day_of_week": dow,
                "hour_of_day": {str(k): v for k, v in hod.items()},
                "streak":      streak,
            },
            "charts":      charts_out,
            "comparison":  comparison_out,
            "currency":    self.currency,
            "date_range": {
                "from": date_from.isoformat() if date_from else None,
                "to":   date_to.isoformat()   if date_to   else None,
            },
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }

    # ── Focused getters ───────────────────────────────────────────────────────

    def kpi_summary(
        self,
        date_from: Optional[datetime] = None,
        date_to:   Optional[datetime] = None,
    ) -> dict:
        """Lightweight KPI-only response (no charts, no comparison)."""
        txns    = self._filter(date_from, date_to)
        summary = spending_summary(txns)
        return {
            "total_spent":          summary.total_spent,
            "total_income":         summary.total_income,
            "net_balance":          summary.net_balance,
            "transaction_count":    summary.transaction_count,
            "avg_transaction":      summary.avg_transaction,
            "avg_daily_spend":      summary.avg_daily_spend,
            "top_category":         summary.top_category,
            "savings_rate_pct":     round(
                max(0, (self.monthly_income - summary.total_spent) / max(self.monthly_income, 1)) * 100, 1
            ),
            "currency":             self.currency,
        }

    def chart_data(
        self,
        date_from: Optional[datetime] = None,
        date_to:   Optional[datetime] = None,
        chart:     Optional[str]      = None,
    ) -> dict:
        """
        Return chart-ready JSON for one or all charts.

        Parameters
        ──────────
        chart : optional name of a single chart to return
                (category_pie | category_bar | monthly_trend | monthly_stacked |
                 weekly_sparkline | merchant_bar | day_of_week |
                 daily_heatmap | cashflow | savings_gauge)
        """
        result = self.compute(date_from, date_to, include_comparison=False)
        charts = result["charts"]

        if chart:
            if chart not in charts:
                raise ValueError(
                    f"Unknown chart: {chart!r}. "
                    f"Available: {sorted(charts.keys())}"
                )
            return {chart: charts[chart]}

        return charts

    def category_breakdown(
        self,
        date_from: Optional[datetime] = None,
        date_to:   Optional[datetime] = None,
    ) -> list[dict]:
        """Category spending sorted by total, with percentage and count."""
        txns = self._filter(date_from, date_to)
        cats = category_totals(txns)
        return sorted(
            [
                {
                    "category":   a.category,
                    "total":      a.total,
                    "count":      a.count,
                    "avg":        a.avg,
                    "min":        a.min_amount,
                    "max":        a.max_amount,
                    "percentage": a.percentage,
                }
                for a in cats.values()
            ],
            key=lambda x: -x["total"],
        )

    def top_merchants(
        self,
        date_from: Optional[datetime] = None,
        date_to:   Optional[datetime] = None,
        top_n:     int = 10,
    ) -> list[dict]:
        txns = self._filter(date_from, date_to)
        return [
            {
                "merchant":         m.merchant,
                "total":            m.total,
                "transaction_count":m.transaction_count,
                "avg_amount":       m.avg_amount,
                "first_seen":       m.first_seen,
                "last_seen":        m.last_seen,
            }
            for m in merchant_totals(txns, top_n=top_n)
        ]

    # ── Comparison helper ─────────────────────────────────────────────────────

    def _build_comparison(
        self,
        current_txns: list[Transaction],
        date_from:    Optional[datetime],
        date_to:      Optional[datetime],
    ) -> dict:
        """Automatically derive the 'previous period' for comparison."""
        if not current_txns:
            return {}

        # Determine period length
        if date_from and date_to:
            delta = date_to - date_from
            prev_end   = date_from - timedelta(seconds=1)
            prev_start = prev_end - delta
        else:
            # Default: compare last 30 days vs prior 30 days
            now        = datetime.now(timezone.utc)
            date_to    = now
            date_from  = now - timedelta(days=30)
            prev_end   = date_from - timedelta(seconds=1)
            prev_start = prev_end - timedelta(days=30)

        prev_txns = [
            t for t in self._all_txns
            if prev_start <= (
                t.date.replace(tzinfo=timezone.utc) if t.date.tzinfo is None else t.date
            ) <= prev_end
        ]

        report = compare_periods(
            current_txns   = current_txns,
            previous_txns  = prev_txns,
            current_label  = _period_label(date_from, date_to),
            previous_label = _period_label(prev_start, prev_end),
        )

        def _delta_dict(d) -> dict:
            return {
                "current":       d.current,
                "previous":      d.previous,
                "delta":         d.delta,
                "pct_change":    d.pct_change,
                "direction":     d.direction,
                "is_improvement":d.is_improvement,
            }

        return {
            "current_label":       report.current_label,
            "previous_label":      report.previous_label,
            "total_spent":         _delta_dict(report.total_spent),
            "total_income":        _delta_dict(report.total_income),
            "net_balance":         _delta_dict(report.net_balance),
            "avg_transaction":     _delta_dict(report.avg_transaction),
            "category_deltas":     {k: _delta_dict(v) for k, v in report.category_deltas.items()},
            "new_categories":      report.new_categories,
            "dropped_categories":  report.dropped_categories,
            "merchant_deltas":     {k: _delta_dict(v) for k, v in report.merchant_deltas.items()},
        }


def _period_label(start: datetime, end: datetime) -> str:
    try:
        return f"{start.strftime('%b %d')} – {end.strftime('%b %d, %Y')}"
    except Exception:
        return "Period"
