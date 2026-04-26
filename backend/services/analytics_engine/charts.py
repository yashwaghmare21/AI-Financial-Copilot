"""
services/analytics_engine/charts.py — Chart-ready JSON builders.

Each function takes aggregated data and returns a dict that can be
passed directly to a Recharts, Chart.js, or D3 component on the frontend.

Chart specs
───────────
  category_pie(...)        → donut/pie chart  { labels, datasets }
  category_bar(...)        → horizontal bar   { labels, datasets }
  monthly_trend_bar(...)   → grouped bar      { labels, datasets }
  monthly_stacked_bar(...) → stacked bar      { labels, datasets }
  daily_heatmap(...)       → calendar heatmap { weeks: [...] }
  weekly_sparkline(...)    → area sparkline   { labels, data }
  merchant_bar(...)        → horizontal bar   { labels, datasets }
  day_of_week_bar(...)     → bar chart        { labels, datasets }
  cashflow_waterfall(...)  → waterfall        { labels, datasets }
  savings_gauge(...)       → gauge widget     { value, min, max, ... }

All colour palettes are defined here so the frontend doesn't need to map them.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from services.analytics_engine.aggregator import (
    CategoryAggregate,
    MonthAggregate,
    MerchantAggregate,
    SpendingSummary,
    WeekAggregate,
)

# ── Colour palette ────────────────────────────────────────────────────────────

CATEGORY_COLOURS: dict[str, str] = {
    "Food":          "#f97316",   # orange
    "Shopping":      "#3b82f6",   # blue
    "Travel":        "#8b5cf6",   # purple
    "Bills":         "#ef4444",   # red
    "Entertainment": "#ec4899",   # pink
    "Subscriptions": "#06b6d4",   # cyan
    "Health":        "#22c55e",   # green
    "Education":     "#eab308",   # yellow
    "Transfers":     "#94a3b8",   # slate
    "Other":         "#64748b",   # dark-slate
}

INCOME_COLOUR   = "#22c55e"
EXPENSE_COLOUR  = "#ef4444"
NET_COLOUR      = "#3b82f6"
SURFACE_COLOUR  = "#1e293b"
MUTED_COLOUR    = "#475569"


def _cat_colour(category: str) -> str:
    return CATEGORY_COLOURS.get(category, "#64748b")


# ── Pie / donut chart ─────────────────────────────────────────────────────────

def category_pie(
    categories: dict[str, CategoryAggregate],
    show_other_threshold: float = 2.0,
) -> dict[str, Any]:
    """
    Category spending as a donut/pie chart.

    Small slices (< show_other_threshold %) are merged into "Other".

    Returns:
    {
      "type": "pie",
      "labels": ["Food", "Shopping", ...],
      "datasets": [{ "data": [...], "backgroundColor": [...] }],
      "total": 45000.0
    }
    """
    sorted_cats = sorted(categories.values(), key=lambda a: -a.total)
    main, small = [], []
    for a in sorted_cats:
        if a.percentage >= show_other_threshold:
            main.append(a)
        else:
            small.append(a)

    labels, data, colours = [], [], []
    for a in main:
        labels.append(a.category)
        data.append(a.total)
        colours.append(_cat_colour(a.category))

    if small:
        other_total = sum(a.total for a in small)
        labels.append("Other")
        data.append(round(other_total, 2))
        colours.append(CATEGORY_COLOURS["Other"])

    return {
        "type": "pie",
        "labels": labels,
        "datasets": [{
            "data":            [round(v, 2) for v in data],
            "backgroundColor": colours,
            "borderWidth":     2,
            "borderColor":     SURFACE_COLOUR,
        }],
        "total": round(sum(a.total for a in categories.values()), 2),
        "meta": {a.category: {"count": a.count, "avg": a.avg} for a in sorted_cats},
    }


def category_bar(
    categories: dict[str, CategoryAggregate],
    top_n: int = 8,
) -> dict[str, Any]:
    """
    Horizontal bar chart: top categories by spend.

    Returns Chart.js–compatible structure.
    """
    sorted_cats = sorted(categories.values(), key=lambda a: -a.total)[:top_n]
    return {
        "type": "bar",
        "orientation": "horizontal",
        "labels": [a.category for a in sorted_cats],
        "datasets": [{
            "label":           "Spending",
            "data":            [a.total for a in sorted_cats],
            "backgroundColor": [_cat_colour(a.category) for a in sorted_cats],
            "borderRadius":    4,
        }],
        "meta": [
            {"category": a.category, "count": a.count,
             "avg": a.avg, "pct": a.percentage}
            for a in sorted_cats
        ],
    }


# ── Monthly trend charts ──────────────────────────────────────────────────────

def monthly_trend_bar(
    months: dict[str, MonthAggregate],
) -> dict[str, Any]:
    """
    Grouped bar chart: monthly income vs. spending with net line overlay.

    Frontend uses this for the main dashboard "Monthly Trends" widget.
    """
    sorted_months = sorted(months.values(), key=lambda m: m.month)
    labels        = [m.label for m in sorted_months]

    return {
        "type": "bar",
        "labels": labels,
        "datasets": [
            {
                "type":            "bar",
                "label":           "Income",
                "data":            [m.total_income for m in sorted_months],
                "backgroundColor": INCOME_COLOUR,
                "borderRadius":    4,
                "order":           2,
            },
            {
                "type":            "bar",
                "label":           "Spending",
                "data":            [m.total_spent for m in sorted_months],
                "backgroundColor": EXPENSE_COLOUR,
                "borderRadius":    4,
                "order":           2,
            },
            {
                "type":        "line",
                "label":       "Net",
                "data":        [m.net for m in sorted_months],
                "borderColor": NET_COLOUR,
                "borderWidth": 2,
                "pointRadius": 3,
                "fill":        False,
                "tension":     0.3,
                "order":       1,
            },
        ],
        "meta": [
            {
                "month":        m.month,
                "label":        m.label,
                "savings_rate": m.savings_rate,
                "debit_count":  m.debit_count,
                "credit_count": m.credit_count,
            }
            for m in sorted_months
        ],
    }


def monthly_stacked_bar(
    months: dict[str, MonthAggregate],
    categories: list[str],
) -> dict[str, Any]:
    """
    Stacked bar chart: spending per category per month.
    Shows how the category mix changes over time.
    """
    sorted_months = sorted(months.values(), key=lambda m: m.month)
    labels = [m.label for m in sorted_months]

    datasets = []
    for cat in categories:
        datasets.append({
            "label":           cat,
            "data":            [m.category_split.get(cat, 0.0) for m in sorted_months],
            "backgroundColor": _cat_colour(cat),
            "stack":           "spending",
            "borderRadius":    2,
        })

    return {
        "type":     "bar",
        "subtype":  "stacked",
        "labels":   labels,
        "datasets": datasets,
    }


# ── Weekly sparkline ──────────────────────────────────────────────────────────

def weekly_sparkline(
    weeks: dict[str, WeekAggregate],
) -> dict[str, Any]:
    """
    Area line chart for weekly spending trend (sparkline variant).
    """
    sorted_weeks = sorted(weeks.values(), key=lambda w: w.week_key)
    return {
        "type":   "area",
        "labels": [w.week_start for w in sorted_weeks],
        "datasets": [{
            "label":           "Weekly Spending",
            "data":            [w.total_spent for w in sorted_weeks],
            "borderColor":     EXPENSE_COLOUR,
            "backgroundColor": f"{EXPENSE_COLOUR}22",
            "fill":            True,
            "tension":         0.4,
            "pointRadius":     2,
        }],
    }


# ── Merchant bar ──────────────────────────────────────────────────────────────

def merchant_bar(
    merchants: list[MerchantAggregate],
) -> dict[str, Any]:
    """
    Horizontal bar chart for top merchants by spend.
    """
    return {
        "type":        "bar",
        "orientation": "horizontal",
        "labels":      [m.merchant for m in merchants],
        "datasets": [{
            "label":           "Total Spent",
            "data":            [m.total for m in merchants],
            "backgroundColor": [
                CATEGORY_COLOURS.get(m.categories[0], "#64748b")
                if m.categories else "#64748b"
                for m in merchants
            ],
            "borderRadius": 4,
        }],
        "meta": [
            {
                "merchant":   m.merchant,
                "count":      m.transaction_count,
                "avg":        m.avg_amount,
                "first_seen": m.first_seen,
                "last_seen":  m.last_seen,
            }
            for m in merchants
        ],
    }


# ── Day-of-week bar ───────────────────────────────────────────────────────────

def day_of_week_bar(
    pattern: dict[str, float],
) -> dict[str, Any]:
    """
    Bar chart: average spending per day of week.
    """
    DAY_ORDER = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    values = [pattern.get(d, 0.0) for d in DAY_ORDER]
    max_v  = max(values) if values else 1.0

    return {
        "type":   "bar",
        "labels": [d[:3] for d in DAY_ORDER],   # "Mon", "Tue", ...
        "datasets": [{
            "label":           "Avg Spend",
            "data":            values,
            "backgroundColor": [
                EXPENSE_COLOUR if v == max_v else f"{EXPENSE_COLOUR}99"
                for v in values
            ],
            "borderRadius": 6,
        }],
        "peak_day": DAY_ORDER[values.index(max_v)] if max_v > 0 else None,
    }


# ── Calendar heatmap ──────────────────────────────────────────────────────────

def daily_heatmap(
    daily: dict[str, float],
    year:  int,
) -> dict[str, Any]:
    """
    GitHub-style calendar heatmap data.

    Returns a list of weeks, each containing 7 day objects:
    {
      "weeks": [
        [{"date": "2024-01-01", "value": 450.0, "level": 2}, ...],
        ...
      ]
    }
    level: 0 (no spend) → 4 (highest spend quartile)
    """
    # Build full-year date range
    start = date(year, 1, 1)
    end   = date(year, 12, 31)

    # Quantile thresholds from actual data
    amounts = [v for v in daily.values() if v > 0]
    if amounts:
        q1 = sorted(amounts)[len(amounts) // 4]
        q2 = sorted(amounts)[len(amounts) // 2]
        q3 = sorted(amounts)[3 * len(amounts) // 4]
    else:
        q1 = q2 = q3 = 1.0

    def _level(v: float) -> int:
        if v <= 0:   return 0
        if v < q1:   return 1
        if v < q2:   return 2
        if v < q3:   return 3
        return 4

    # Pad to start on Monday
    pad_days = start.weekday()   # 0=Mon
    weeks: list[list[dict]] = []
    current_week: list[dict] = []

    for i in range(pad_days):
        current_week.append({"date": None, "value": 0.0, "level": 0})

    current = start
    while current <= end:
        ds    = str(current)
        value = daily.get(ds, 0.0)
        current_week.append({"date": ds, "value": value, "level": _level(value)})

        if len(current_week) == 7:
            weeks.append(current_week)
            current_week = []
        current += timedelta(days=1)

    if current_week:
        while len(current_week) < 7:
            current_week.append({"date": None, "value": 0.0, "level": 0})
        weeks.append(current_week)

    return {
        "type":       "heatmap",
        "year":       year,
        "weeks":      weeks,
        "thresholds": {"q1": round(q1, 2), "q2": round(q2, 2), "q3": round(q3, 2)},
        "max_value":  round(max(amounts), 2) if amounts else 0.0,
    }


# ── Cashflow waterfall ────────────────────────────────────────────────────────

def cashflow_waterfall(
    months: dict[str, MonthAggregate],
    opening_balance: float = 0.0,
) -> dict[str, Any]:
    """
    Waterfall chart showing running balance change month by month.
    Each bar shows the net change; a connector line tracks the running total.
    """
    sorted_months = sorted(months.values(), key=lambda m: m.month)
    running = opening_balance
    labels, bars, connectors, colours = [], [], [], []

    for m in sorted_months:
        labels.append(m.label)
        bars.append(round(m.net, 2))
        running += m.net
        connectors.append(round(running, 2))
        colours.append(INCOME_COLOUR if m.net >= 0 else EXPENSE_COLOUR)

    return {
        "type":   "waterfall",
        "labels": labels,
        "datasets": [
            {
                "label":           "Monthly Net",
                "data":            bars,
                "backgroundColor": colours,
                "borderRadius":    4,
            },
            {
                "type":        "line",
                "label":       "Running Balance",
                "data":        connectors,
                "borderColor": NET_COLOUR,
                "borderWidth": 2,
                "fill":        False,
                "tension":     0.2,
                "pointRadius": 3,
            },
        ],
        "opening_balance": round(opening_balance, 2),
        "closing_balance": round(running, 2),
    }


# ── Savings gauge ─────────────────────────────────────────────────────────────

def savings_gauge(
    summary: SpendingSummary,
    monthly_income: float,
) -> dict[str, Any]:
    """
    Gauge/arc widget for savings rate.
    Returns value as percentage (0–100) with zone thresholds.
    """
    income = max(monthly_income, summary.total_income, 1.0)
    savings_rate = max(0.0, (income - summary.total_spent) / income) * 100

    return {
        "type":  "gauge",
        "value": round(savings_rate, 1),
        "min":   0,
        "max":   100,
        "zones": [
            {"from": 0,  "to": 10, "color": "#ef4444", "label": "Critical"},
            {"from": 10, "to": 20, "color": "#f97316", "label": "Low"},
            {"from": 20, "to": 35, "color": "#eab308", "label": "Fair"},
            {"from": 35, "to": 50, "color": "#22c55e", "label": "Good"},
            {"from": 50, "to": 100,"color": "#16a34a", "label": "Excellent"},
        ],
        "needle_color":  "#ffffff",
        "label":         f"{savings_rate:.1f}% saved",
    }
