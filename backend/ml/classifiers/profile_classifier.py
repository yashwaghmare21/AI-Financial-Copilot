"""
ml/classifiers/profile_classifier.py — Classify users into financial behavior profiles.
"""
from __future__ import annotations
from models.transaction import Transaction, TransactionType, Category


PROFILE_LABELS = {
    "saver":            "Saver 🏦",
    "balanced":         "Balanced Spender ⚖️",
    "lifestyle":        "Lifestyle Spender 🛍️",
    "impulsive":        "Impulsive Spender ⚡",
}

LIFESTYLE_CATEGORIES = {Category.ENTERTAINMENT, Category.SHOPPING, Category.TRAVEL}
ESSENTIAL_CATEGORIES = {Category.FOOD, Category.BILLS, Category.HEALTH}


def classify_profile(transactions: list[Transaction], monthly_income: float) -> dict:
    """
    Classify user spending personality from transaction history.
    Returns profile label, description, and key metrics.
    """
    if not transactions:
        return {
            "profile": "unknown",
            "label": "Unknown",
            "description": "Add transactions to unlock your financial profile.",
            "metrics": {},
        }

    debits = [t for t in transactions if t.transaction_type == TransactionType.DEBIT]
    if not debits:
        return {
            "profile": "saver",
            "label": PROFILE_LABELS["saver"],
            "description": "You have no recorded expenses — you appear to be a strong saver!",
            "metrics": {},
        }

    total_spent = sum(t.amount for t in debits)
    effective_income = max(monthly_income, 1.0)
    spend_ratio = total_spent / effective_income

    # Category ratios
    cat_totals: dict[Category, float] = {}
    for t in debits:
        cat_totals[t.category] = cat_totals.get(t.category, 0.0) + t.amount

    lifestyle_spend = sum(cat_totals.get(c, 0) for c in LIFESTYLE_CATEGORIES)
    essential_spend = sum(cat_totals.get(c, 0) for c in ESSENTIAL_CATEGORIES)
    lifestyle_ratio = lifestyle_spend / (total_spent or 1)
    essential_ratio = essential_spend / (total_spent or 1)

    # Transaction frequency (impulsiveness proxy)
    import statistics
    from collections import defaultdict
    daily_counts: dict[str, int] = defaultdict(int)
    for t in debits:
        daily_counts[t.date.strftime("%Y-%m-%d")] += 1

    avg_daily_txns = statistics.mean(daily_counts.values()) if daily_counts else 0

    # ── Decision tree ─────────────────────────────────────────────────────────
    if spend_ratio < 0.60 and lifestyle_ratio < 0.25:
        profile = "saver"
        description = (
            "You spend well below your income and keep lifestyle expenses minimal. "
            "You're building solid financial security."
        )
    elif avg_daily_txns > 5 and lifestyle_ratio > 0.40:
        profile = "impulsive"
        description = (
            "You make frequent purchases with a high share going to lifestyle categories. "
            "Creating a budget cap for discretionary spending could help."
        )
    elif lifestyle_ratio > 0.35:
        profile = "lifestyle"
        description = (
            "You allocate a significant portion of your budget to lifestyle experiences. "
            "Balance this with a consistent savings plan."
        )
    else:
        profile = "balanced"
        description = (
            "You have a healthy mix of essential and discretionary spending "
            "with a reasonable savings rate."
        )

    return {
        "profile": profile,
        "label": PROFILE_LABELS[profile],
        "description": description,
        "metrics": {
            "spend_ratio": round(spend_ratio, 3),
            "lifestyle_ratio": round(lifestyle_ratio, 3),
            "essential_ratio": round(essential_ratio, 3),
            "avg_daily_transactions": round(avg_daily_txns, 1),
        },
    }
