"""
services/analytics_engine/comparator.py — Period-over-period comparison.

Compares two sets of transactions (current period vs. previous period)
and produces delta metrics for the "vs last month" badges on the dashboard.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Optional

from models.transaction import Transaction, TransactionType
from services.analytics_engine.aggregator import (
    category_totals, spending_summary, monthly_totals,
)


@dataclass
class PeriodDelta:
    """Absolute and percentage change between two periods."""
    current:    float
    previous:   float
    delta:      float          # current - previous
    pct_change: float          # (delta / previous) * 100, or None if previous=0
    direction:  str            # "up" | "down" | "flat"
    is_improvement: bool       # True when "down" is good (spending) or "up" is good (income)


@dataclass
class ComparisonReport:
    """Full period comparison result."""
    current_label:   str
    previous_label:  str

    total_spent:     PeriodDelta
    total_income:    PeriodDelta
    net_balance:     PeriodDelta
    avg_transaction: PeriodDelta

    category_deltas: dict[str, PeriodDelta]   # category → delta
    new_categories:  list[str]                # appeared in current but not previous
    dropped_categories: list[str]             # were in previous but not current

    merchant_deltas: dict[str, PeriodDelta]   # merchant → delta (top merchants)


def _delta(current: float, previous: float, higher_is_better: bool = True) -> PeriodDelta:
    diff = current - previous
    pct  = round((diff / previous * 100) if previous else 0.0, 1)

    if abs(diff) < 0.01:
        direction = "flat"
    elif diff > 0:
        direction = "up"
    else:
        direction = "down"

    is_improvement = (direction == "up") if higher_is_better else (direction == "down")

    return PeriodDelta(
        current         = round(current,  2),
        previous        = round(previous, 2),
        delta           = round(diff, 2),
        pct_change      = pct,
        direction       = direction,
        is_improvement  = is_improvement,
    )


def compare_periods(
    current_txns:  list[Transaction],
    previous_txns: list[Transaction],
    current_label:  str = "This Period",
    previous_label: str = "Last Period",
    top_merchants:  int = 5,
) -> ComparisonReport:
    """
    Build a full comparison report between two transaction sets.

    Parameters
    ──────────
    current_txns   : transactions in the current period (e.g. this month)
    previous_txns  : transactions in the reference period (e.g. last month)
    current_label  : human-readable name for current period
    previous_label : human-readable name for previous period
    top_merchants  : how many merchant deltas to include
    """
    cur = spending_summary(current_txns)
    prv = spending_summary(previous_txns)

    # ── Top-level KPIs ────────────────────────────────────────────────────────
    total_spent     = _delta(cur.total_spent,     prv.total_spent,     higher_is_better=False)
    total_income    = _delta(cur.total_income,    prv.total_income,    higher_is_better=True)
    net_balance     = _delta(cur.net_balance,     prv.net_balance,     higher_is_better=True)
    avg_transaction = _delta(cur.avg_transaction, prv.avg_transaction, higher_is_better=False)

    # ── Category deltas ───────────────────────────────────────────────────────
    cur_cats = category_totals(current_txns)
    prv_cats = category_totals(previous_txns)

    all_cats         = set(cur_cats) | set(prv_cats)
    new_categories   = sorted(set(cur_cats) - set(prv_cats))
    dropped_cats     = sorted(set(prv_cats) - set(cur_cats))

    category_deltas: dict[str, PeriodDelta] = {}
    for cat in sorted(all_cats):
        cur_total = cur_cats[cat].total if cat in cur_cats else 0.0
        prv_total = prv_cats[cat].total if cat in prv_cats else 0.0
        category_deltas[cat] = _delta(cur_total, prv_total, higher_is_better=False)

    # ── Merchant deltas (top merchants by combined spend) ─────────────────────
    def _merch_totals(txns: list[Transaction]) -> dict[str, float]:
        totals: dict[str, float] = {}
        for t in txns:
            if t.transaction_type == TransactionType.DEBIT and t.merchant:
                m = t.merchant.strip()
                totals[m] = totals.get(m, 0.0) + t.amount
        return totals

    cur_merch = _merch_totals(current_txns)
    prv_merch = _merch_totals(previous_txns)

    # Union top-N merchants sorted by current period spend
    top_m = sorted(
        set(cur_merch) | set(prv_merch),
        key=lambda m: cur_merch.get(m, 0.0),
        reverse=True,
    )[:top_merchants]

    merchant_deltas: dict[str, PeriodDelta] = {
        m: _delta(cur_merch.get(m, 0.0), prv_merch.get(m, 0.0), higher_is_better=False)
        for m in top_m
    }

    return ComparisonReport(
        current_label      = current_label,
        previous_label     = previous_label,
        total_spent        = total_spent,
        total_income       = total_income,
        net_balance        = net_balance,
        avg_transaction    = avg_transaction,
        category_deltas    = category_deltas,
        new_categories     = new_categories,
        dropped_categories = dropped_cats,
        merchant_deltas    = merchant_deltas,
    )


def split_by_period(
    transactions: list[Transaction],
    current_start: "datetime",
    current_end:   "datetime",
    previous_start: "datetime",
    previous_end:   "datetime",
) -> tuple[list[Transaction], list[Transaction]]:
    """
    Split a flat transaction list into (current_period, previous_period).
    Both ends are inclusive.
    """
    from datetime import timezone

    def _in_range(t: Transaction, start, end) -> bool:
        d = t.date
        # Make both timezone-aware for comparison
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        s = start.replace(tzinfo=timezone.utc) if start.tzinfo is None else start
        e = end.replace(tzinfo=timezone.utc)   if end.tzinfo   is None else end
        return s <= d <= e

    return (
        [t for t in transactions if _in_range(t, current_start,  current_end)],
        [t for t in transactions if _in_range(t, previous_start, previous_end)],
    )
