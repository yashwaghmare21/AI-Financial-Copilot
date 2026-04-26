"""
services/analytics_engine/aggregator.py

All functions are pure (no I/O, no DB), operating on a list[Transaction].

Exported functions
──────────────────
  category_totals(txns)         → dict[str, CategoryAggregate]
  monthly_totals(txns)          → dict[str, MonthAggregate]
  weekly_totals(txns)           → dict[str, WeekAggregate]
  merchant_totals(txns, n)      → list[MerchantAggregate]
  daily_spending(txns)          → dict[str, float]
  spending_summary(txns)        → SpendingSummary
  day_of_week_pattern(txns)     → dict[str, float]
  hour_of_day_pattern(txns)     → dict[int, float]
  spending_streak(txns)         → dict
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Optional

from models.transaction import Transaction, TransactionType


# ── Data classes (internal, not Pydantic — keep them fast) ───────────────────

@dataclass
class CategoryAggregate:
    category:    str
    total:       float = 0.0
    count:       int   = 0
    avg:         float = 0.0
    min_amount:  float = 0.0
    max_amount:  float = 0.0
    percentage:  float = 0.0          # % of total spend (filled by caller)
    transactions: list = field(default_factory=list, repr=False)


@dataclass
class MonthAggregate:
    month:         str    # "2024-01"
    label:         str    # "Jan 2024"
    total_spent:   float = 0.0
    total_income:  float = 0.0
    net:           float = 0.0
    debit_count:   int   = 0
    credit_count:  int   = 0
    avg_debit:     float = 0.0
    savings_rate:  float = 0.0        # net / income  (0–1)
    category_split: dict[str, float] = field(default_factory=dict)


@dataclass
class WeekAggregate:
    week_key:     str    # "2024-W03"
    week_start:   str    # "2024-01-15" (Monday)
    total_spent:  float = 0.0
    total_income: float = 0.0
    debit_count:  int   = 0


@dataclass
class MerchantAggregate:
    merchant:         str
    total:            float
    transaction_count:int
    avg_amount:       float
    first_seen:       str   # ISO date
    last_seen:        str   # ISO date
    categories:       list[str] = field(default_factory=list)


@dataclass
class SpendingSummary:
    total_spent:           float
    total_income:          float
    net_balance:           float
    transaction_count:     int
    debit_count:           int
    credit_count:          int
    avg_transaction:       float
    avg_daily_spend:       float
    highest_single_spend:  float
    highest_merchant:      Optional[str]
    top_category:          Optional[str]
    active_days:           int           # days with at least one transaction
    date_range_days:       int           # total calendar days in range
    spend_frequency:       float         # debits per day


# ── Helpers ───────────────────────────────────────────────────────────────────

def _month_label(ym: str) -> str:
    """'2024-01' → 'Jan 2024'"""
    try:
        dt = datetime.strptime(ym, "%Y-%m")
        return dt.strftime("%b %Y")
    except ValueError:
        return ym


def _week_start(dt: datetime) -> date:
    """Return the Monday of the ISO week containing dt."""
    return (dt.date() - __import__("datetime").timedelta(days=dt.weekday()))


# ── Core aggregators ──────────────────────────────────────────────────────────

def category_totals(
    transactions: list[Transaction],
    total_spend: Optional[float] = None,
) -> dict[str, CategoryAggregate]:
    """
    Aggregate debit transactions by spending category.
    Returns a dict keyed by category value (e.g. "Food").
    """
    agg: dict[str, CategoryAggregate] = {}

    for txn in transactions:
        if txn.transaction_type != TransactionType.DEBIT:
            continue
        cat = txn.category.value if hasattr(txn.category, "value") else str(txn.category)

        if cat not in agg:
            agg[cat] = CategoryAggregate(
                category   = cat,
                min_amount = txn.amount,
                max_amount = txn.amount,
            )
        a = agg[cat]
        a.total       += txn.amount
        a.count       += 1
        a.min_amount   = min(a.min_amount, txn.amount)
        a.max_amount   = max(a.max_amount, txn.amount)
        a.transactions.append(txn)

    # Compute averages + percentages
    total = total_spend if total_spend is not None else sum(a.total for a in agg.values())
    for a in agg.values():
        a.avg        = round(a.total / a.count, 2) if a.count else 0.0
        a.total      = round(a.total, 2)
        a.percentage = round((a.total / total * 100) if total else 0.0, 2)

    return agg


def monthly_totals(transactions: list[Transaction]) -> dict[str, MonthAggregate]:
    """
    Aggregate transactions by calendar month (YYYY-MM key).
    Includes per-month category split for stacked bar charts.
    """
    agg: dict[str, MonthAggregate] = {}
    cat_by_month: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))

    for txn in transactions:
        key = txn.date.strftime("%Y-%m")
        if key not in agg:
            agg[key] = MonthAggregate(month=key, label=_month_label(key))
        m = agg[key]

        if txn.transaction_type == TransactionType.DEBIT:
            m.total_spent  += txn.amount
            m.debit_count  += 1
            cat = txn.category.value if hasattr(txn.category, "value") else str(txn.category)
            cat_by_month[key][cat] += txn.amount
        else:
            m.total_income += txn.amount
            m.credit_count += 1

    # Finalise each month
    for key, m in agg.items():
        m.total_spent  = round(m.total_spent, 2)
        m.total_income = round(m.total_income, 2)
        m.net          = round(m.total_income - m.total_spent, 2)
        m.avg_debit    = round(m.total_spent / m.debit_count, 2) if m.debit_count else 0.0
        m.savings_rate = round(m.net / m.total_income, 4) if m.total_income else 0.0
        m.category_split = {
            cat: round(total, 2)
            for cat, total in sorted(cat_by_month[key].items(), key=lambda x: -x[1])
        }

    return dict(sorted(agg.items()))


def weekly_totals(transactions: list[Transaction]) -> dict[str, WeekAggregate]:
    """Aggregate by ISO calendar week (YYYY-Www key)."""
    agg: dict[str, WeekAggregate] = {}

    for txn in transactions:
        week_start = _week_start(txn.date)
        iso = txn.date.isocalendar()
        key = f"{iso.year}-W{iso.week:02d}"

        if key not in agg:
            agg[key] = WeekAggregate(
                week_key   = key,
                week_start = str(week_start),
            )
        w = agg[key]
        if txn.transaction_type == TransactionType.DEBIT:
            w.total_spent  += txn.amount
            w.debit_count  += 1
        else:
            w.total_income += txn.amount

    for w in agg.values():
        w.total_spent  = round(w.total_spent, 2)
        w.total_income = round(w.total_income, 2)

    return dict(sorted(agg.items()))


def merchant_totals(
    transactions: list[Transaction],
    top_n: int = 10,
) -> list[MerchantAggregate]:
    """
    Aggregate debit transactions by merchant name.
    Returns top_n merchants sorted by total spend descending.
    """
    agg: dict[str, dict] = {}

    for txn in transactions:
        if txn.transaction_type != TransactionType.DEBIT or not txn.merchant:
            continue
        m = txn.merchant.strip()
        if not m:
            continue
        cat = txn.category.value if hasattr(txn.category, "value") else str(txn.category)

        if m not in agg:
            agg[m] = {
                "total":      0.0,
                "count":      0,
                "amounts":    [],
                "dates":      [],
                "categories": set(),
            }
        d = agg[m]
        d["total"]  += txn.amount
        d["count"]  += 1
        d["amounts"].append(txn.amount)
        d["dates"].append(txn.date.date())
        d["categories"].add(cat)

    results = []
    for merchant, d in sorted(agg.items(), key=lambda x: -x[1]["total"])[:top_n]:
        results.append(MerchantAggregate(
            merchant          = merchant,
            total             = round(d["total"], 2),
            transaction_count = d["count"],
            avg_amount        = round(d["total"] / d["count"], 2),
            first_seen        = str(min(d["dates"])),
            last_seen         = str(max(d["dates"])),
            categories        = list(d["categories"]),
        ))
    return results


def daily_spending(transactions: list[Transaction]) -> dict[str, float]:
    """
    Return daily debit totals as {ISO-date: amount}.
    Sorted chronologically. Used for the sparkline / calendar heatmap.
    """
    daily: dict[str, float] = defaultdict(float)
    for txn in transactions:
        if txn.transaction_type == TransactionType.DEBIT:
            daily[str(txn.date.date())] += txn.amount

    return {k: round(v, 2) for k, v in sorted(daily.items())}


def spending_summary(transactions: list[Transaction]) -> SpendingSummary:
    """Compute the top-level KPI summary for the dashboard header."""
    if not transactions:
        return SpendingSummary(
            total_spent=0, total_income=0, net_balance=0,
            transaction_count=0, debit_count=0, credit_count=0,
            avg_transaction=0, avg_daily_spend=0,
            highest_single_spend=0, highest_merchant=None,
            top_category=None, active_days=0, date_range_days=0,
            spend_frequency=0,
        )

    debits  = [t for t in transactions if t.transaction_type == TransactionType.DEBIT]
    credits = [t for t in transactions if t.transaction_type == TransactionType.CREDIT]

    total_spent  = sum(t.amount for t in debits)
    total_income = sum(t.amount for t in credits)

    # Date range
    all_dates = [t.date.date() for t in transactions]
    min_date, max_date = min(all_dates), max(all_dates)
    date_range_days = (max_date - min_date).days + 1
    active_days     = len({t.date.date() for t in transactions})

    # Highest single debit
    highest = max((t.amount for t in debits), default=0)
    highest_txn = next((t for t in debits if t.amount == highest), None)

    # Top merchant by spend
    merch = merchant_totals(transactions, top_n=1)
    top_merch = merch[0].merchant if merch else None

    # Top category
    cat_agg = category_totals(debits)
    top_cat = max(cat_agg.values(), key=lambda a: a.total).category if cat_agg else None

    return SpendingSummary(
        total_spent           = round(total_spent, 2),
        total_income          = round(total_income, 2),
        net_balance           = round(total_income - total_spent, 2),
        transaction_count     = len(transactions),
        debit_count           = len(debits),
        credit_count          = len(credits),
        avg_transaction       = round(total_spent / len(debits), 2) if debits else 0.0,
        avg_daily_spend       = round(total_spent / active_days, 2) if active_days else 0.0,
        highest_single_spend  = round(highest, 2),
        highest_merchant      = highest_txn.merchant if highest_txn else None,
        top_category          = top_cat,
        active_days           = active_days,
        date_range_days       = date_range_days,
        spend_frequency       = round(len(debits) / date_range_days, 3) if date_range_days else 0.0,
    )


def day_of_week_pattern(transactions: list[Transaction]) -> dict[str, float]:
    """
    Average debit amount per day of week.
    Returns {day_name: avg_spend} sorted Mon → Sun.
    Useful for a bar chart showing "You spend most on Fridays".
    """
    DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    daily_totals: dict[int, list[float]] = {i: [] for i in range(7)}

    for txn in transactions:
        if txn.transaction_type == TransactionType.DEBIT:
            dow = txn.date.weekday()   # 0 = Monday
            daily_totals[dow].append(txn.amount)

    return {
        DAY_NAMES[i]: round(
            sum(amounts) / len(amounts) if amounts else 0.0, 2
        )
        for i, amounts in daily_totals.items()
    }


def hour_of_day_pattern(transactions: list[Transaction]) -> dict[int, float]:
    """
    Total debit amount per hour of day (0–23).
    Reveals peak spending hours for the heatmap widget.
    """
    hourly: dict[int, float] = defaultdict(float)
    for txn in transactions:
        if txn.transaction_type == TransactionType.DEBIT:
            hourly[txn.date.hour] += txn.amount

    return {h: round(hourly.get(h, 0.0), 2) for h in range(24)}


def spending_streak(transactions: list[Transaction]) -> dict:
    """
    Calculate the current and longest spending-free streak.
    A "spending-free" day has zero debit transactions.
    """
    import datetime as dt_mod

    debit_dates = {t.date.date() for t in transactions if t.transaction_type == TransactionType.DEBIT}
    if not debit_dates:
        return {"current_streak_days": 0, "longest_streak_days": 0, "last_spend_date": None}

    min_d = min(debit_dates)
    max_d = max(debit_dates)
    today = dt_mod.date.today()

    # Current streak: consecutive days from today backward with no spending
    current = 0
    check = today
    while check > min_d:
        if check not in debit_dates:
            current += 1
        else:
            break
        check -= dt_mod.timedelta(days=1)

    # Longest streak in range
    longest = current_run = 0
    check = min_d
    while check <= max_d:
        if check not in debit_dates:
            current_run += 1
            longest = max(longest, current_run)
        else:
            current_run = 0
        check += dt_mod.timedelta(days=1)

    return {
        "current_streak_days": current,
        "longest_streak_days": longest,
        "last_spend_date":     str(max(debit_dates)),
    }
