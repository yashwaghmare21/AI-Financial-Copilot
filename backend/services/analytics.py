"""
services/analytics.py — Aggregate transaction data into analytics summaries.
"""
from collections import defaultdict
from models.transaction import Transaction, TransactionType
from models.schemas import AnalyticsSummary, CategoryBreakdown, MonthlyTrend, MerchantStat


def compute_analytics(transactions: list[Transaction]) -> AnalyticsSummary:
    if not transactions:
        return AnalyticsSummary(
            total_spent=0, total_income=0, net_balance=0,
            top_category="N/A", transaction_count=0,
            avg_transaction_amount=0,
            category_breakdown=[], monthly_trends=[], top_merchants=[],
        )

    debits  = [t for t in transactions if t.transaction_type == TransactionType.DEBIT]
    credits = [t for t in transactions if t.transaction_type == TransactionType.CREDIT]

    total_spent  = sum(t.amount for t in debits)
    total_income = sum(t.amount for t in credits)
    net_balance  = total_income - total_spent
    avg_amount   = total_spent / len(debits) if debits else 0

    # ── Category breakdown ────────────────────────────────────────────────────
    cat_totals: dict[str, float] = defaultdict(float)
    cat_counts: dict[str, int]   = defaultdict(int)
    for t in debits:
        cat_totals[t.category.value] += t.amount
        cat_counts[t.category.value] += 1

    category_breakdown = [
        CategoryBreakdown(
            category=cat,
            total=round(total, 2),
            count=cat_counts[cat],
            percentage=round((total / total_spent * 100) if total_spent else 0, 2),
        )
        for cat, total in sorted(cat_totals.items(), key=lambda x: -x[1])
    ]
    top_category = category_breakdown[0].category if category_breakdown else "N/A"

    # ── Monthly trends ────────────────────────────────────────────────────────
    monthly_spent:  dict[str, float] = defaultdict(float)
    monthly_income: dict[str, float] = defaultdict(float)
    for t in transactions:
        key = t.date.strftime("%Y-%m")
        if t.transaction_type == TransactionType.DEBIT:
            monthly_spent[key] += t.amount
        else:
            monthly_income[key] += t.amount

    all_months = sorted(set(monthly_spent) | set(monthly_income))
    monthly_trends = [
        MonthlyTrend(
            month=m,
            total_spent=round(monthly_spent.get(m, 0), 2),
            total_income=round(monthly_income.get(m, 0), 2),
            net=round(monthly_income.get(m, 0) - monthly_spent.get(m, 0), 2),
        )
        for m in all_months
    ]

    # ── Top merchants ─────────────────────────────────────────────────────────
    merchant_totals: dict[str, float] = defaultdict(float)
    merchant_counts: dict[str, int]   = defaultdict(int)
    for t in debits:
        if t.merchant:
            merchant_totals[t.merchant] += t.amount
            merchant_counts[t.merchant] += 1

    top_merchants = [
        MerchantStat(
            merchant=m,
            total=round(v, 2),
            transaction_count=merchant_counts[m],
        )
        for m, v in sorted(merchant_totals.items(), key=lambda x: -x[1])[:10]
    ]

    return AnalyticsSummary(
        total_spent=round(total_spent, 2),
        total_income=round(total_income, 2),
        net_balance=round(net_balance, 2),
        top_category=top_category,
        transaction_count=len(transactions),
        avg_transaction_amount=round(avg_amount, 2),
        category_breakdown=category_breakdown,
        monthly_trends=monthly_trends,
        top_merchants=top_merchants,
    )
