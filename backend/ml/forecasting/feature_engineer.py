"""
ml/forecasting/feature_engineer.py

Converts a list[Transaction] into pandas DataFrames ready for Prophet / ARIMA.

Exported
────────
  build_daily_series(transactions)  → DailyData
  build_spend_series(transactions)  → pd.DataFrame   (ds, y = daily debit)
  build_balance_series(transactions)→ pd.DataFrame   (ds, y = cumulative net)
  build_category_series(transactions, category) → pd.DataFrame
  compute_training_stats(transactions)          → TrainingStats
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Optional

import pandas as pd

from models.transaction import Transaction, TransactionType, Category


@dataclass
class DailyData:
    """Intermediate daily aggregation — both spend and balance."""
    spend_df:    pd.DataFrame   # columns: ds (datetime), y (float >= 0)
    balance_df:  pd.DataFrame   # columns: ds (datetime), y (cumulative net)
    n_days:      int            # calendar days with data
    n_records:   int            # total transaction count
    start_date:  Optional[date]
    end_date:    Optional[date]
    has_income:  bool
    has_debits:  bool


@dataclass
class TrainingStats:
    """Summary statistics about the training window."""
    n_records:         int
    n_days:            int            # unique days with transactions
    calendar_days:     int            # end - start (span)
    start_date:        Optional[str]  # ISO
    end_date:          Optional[str]  # ISO
    avg_daily_spend:   float
    avg_daily_income:  float
    avg_net_daily:     float
    total_spend:       float
    total_income:      float
    net:               float
    current_balance:   float          # sum of all signed transactions
    spend_cv:          float          # coefficient of variation of daily spend
    has_weekly_pattern: bool          # True if enough data for weekly seasonality
    data_quality:      str            # "high" | "medium" | "low"
    category_totals:   dict[str, float] = field(default_factory=dict)


def _ensure_tz(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def build_daily_series(transactions: list[Transaction]) -> DailyData:
    """
    Aggregate transactions to daily level for both spend and cumulative balance.
    Fills gaps (days with no transactions) with 0 for spend, last balance for balance.
    """
    if not transactions:
        empty = pd.DataFrame(columns=["ds", "y"])
        return DailyData(
            spend_df=empty, balance_df=empty,
            n_days=0, n_records=0,
            start_date=None, end_date=None,
            has_income=False, has_debits=False,
        )

    # Aggregate to daily
    daily_spend:  dict[date, float] = defaultdict(float)
    daily_net:    dict[date, float] = defaultdict(float)

    has_income = has_debits = False
    for txn in transactions:
        d = _ensure_tz(txn.date).date()
        if txn.transaction_type == TransactionType.DEBIT:
            daily_spend[d] += txn.amount
            daily_net[d]   -= txn.amount
            has_debits = True
        else:
            daily_net[d]   += txn.amount
            has_income = True

    if not daily_spend and not daily_net:
        empty = pd.DataFrame(columns=["ds", "y"])
        return DailyData(spend_df=empty, balance_df=empty, n_days=0, n_records=0,
                         start_date=None, end_date=None,
                         has_income=False, has_debits=False)

    all_days   = sorted(set(daily_spend) | set(daily_net))
    start_date = all_days[0]
    end_date   = all_days[-1]

    # Fill every calendar day in range
    full_range = pd.date_range(start=str(start_date), end=str(end_date), freq="D")

    spend_rows   = []
    balance_rows = []
    running_bal  = 0.0

    for d in full_range:
        day = d.date()
        spend  = daily_spend.get(day, 0.0)
        net    = daily_net.get(day, 0.0)
        running_bal += net

        spend_rows.append({"ds": d, "y": spend})
        balance_rows.append({"ds": d, "y": running_bal})

    spend_df   = pd.DataFrame(spend_rows)
    balance_df = pd.DataFrame(balance_rows)

    n_days = len(full_range)

    return DailyData(
        spend_df   = spend_df,
        balance_df = balance_df,
        n_days     = n_days,
        n_records  = len(transactions),
        start_date = start_date,
        end_date   = end_date,
        has_income = has_income,
        has_debits = has_debits,
    )


def build_spend_series(transactions: list[Transaction]) -> pd.DataFrame:
    """Return daily spend as Prophet-ready DataFrame {ds, y}."""
    return build_daily_series(transactions).spend_df


def build_balance_series(transactions: list[Transaction]) -> pd.DataFrame:
    """Return cumulative net balance as Prophet-ready DataFrame {ds, y}."""
    return build_daily_series(transactions).balance_df


def build_category_series(
    transactions: list[Transaction],
    category: str,
) -> pd.DataFrame:
    """Daily spend for a single category — for per-category forecasting."""
    daily: dict[date, float] = defaultdict(float)
    for txn in transactions:
        if (txn.transaction_type == TransactionType.DEBIT
                and hasattr(txn.category, "value")
                and txn.category.value == category):
            d = _ensure_tz(txn.date).date()
            daily[d] += txn.amount

    if not daily:
        return pd.DataFrame(columns=["ds", "y"])

    rows = [{"ds": pd.Timestamp(str(d)), "y": v} for d, v in sorted(daily.items())]
    return pd.DataFrame(rows)


def compute_training_stats(transactions: list[Transaction]) -> TrainingStats:
    """Compute summary statistics about the transaction window."""
    if not transactions:
        return TrainingStats(
            n_records=0, n_days=0, calendar_days=0,
            start_date=None, end_date=None,
            avg_daily_spend=0, avg_daily_income=0, avg_net_daily=0,
            total_spend=0, total_income=0, net=0, current_balance=0,
            spend_cv=0, has_weekly_pattern=False, data_quality="low",
        )

    debits  = [t for t in transactions if t.transaction_type == TransactionType.DEBIT]
    credits = [t for t in transactions if t.transaction_type == TransactionType.CREDIT]

    total_spend  = sum(t.amount for t in debits)
    total_income = sum(t.amount for t in credits)
    net          = total_income - total_spend

    dates    = [_ensure_tz(t.date).date() for t in transactions]
    start_d  = min(dates)
    end_d    = max(dates)
    cal_days = max(1, (end_d - start_d).days + 1)
    n_days   = len({_ensure_tz(t.date).date() for t in transactions})

    avg_daily_spend  = total_spend  / cal_days
    avg_daily_income = total_income / cal_days
    avg_net_daily    = net          / cal_days

    # Coefficient of variation of daily spend
    daily_spend: dict[date, float] = defaultdict(float)
    for t in debits:
        daily_spend[_ensure_tz(t.date).date()] += t.amount

    daily_vals = list(daily_spend.values())
    if len(daily_vals) >= 2:
        import statistics
        mean = statistics.mean(daily_vals)
        std  = statistics.stdev(daily_vals)
        cv   = std / mean if mean > 0 else 0.0
    else:
        cv = 0.0

    # Category totals
    cat_totals: dict[str, float] = defaultdict(float)
    for t in debits:
        cat = t.category.value if hasattr(t.category, "value") else str(t.category)
        cat_totals[cat] += t.amount

    # Data quality
    if n_days >= 60 and len(transactions) >= 50:
        quality = "high"
    elif n_days >= 14 and len(transactions) >= 14:
        quality = "medium"
    else:
        quality = "low"

    return TrainingStats(
        n_records         = len(transactions),
        n_days            = n_days,
        calendar_days     = cal_days,
        start_date        = str(start_d),
        end_date          = str(end_d),
        avg_daily_spend   = round(avg_daily_spend, 2),
        avg_daily_income  = round(avg_daily_income, 2),
        avg_net_daily     = round(avg_net_daily, 2),
        total_spend       = round(total_spend, 2),
        total_income      = round(total_income, 2),
        net               = round(net, 2),
        current_balance   = round(net, 2),
        spend_cv          = round(cv, 4),
        has_weekly_pattern = n_days >= 14,
        data_quality      = quality,
        category_totals   = dict(cat_totals),
    )
