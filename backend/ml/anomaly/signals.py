"""
ml/anomaly/signals.py — Individual fraud signal detectors.

Each signal is a pure function:
    signal_*(transaction, context) → FraudSignal | None

A FraudSignal carries:
    name        — machine-readable signal identifier
    weight      — contribution to composite score  (0.0–1.0)
    triggered   — bool
    severity    — "low" | "medium" | "high" | "critical"
    evidence    — human-readable explanation
    meta        — dict of raw numeric evidence

The 10 signals
──────────────
  1. amount_spike        — transaction > N std-devs above personal mean
  2. new_merchant        — first time this merchant appears for this user
  3. odd_hour            — charged outside 06:00–23:00 local time
  4. velocity_burst      — multiple transactions in a short time window
  5. round_large_amount  — large round-number transfer (social-engineering signal)
  6. keyword_match       — suspicious keywords in description
  7. merchant_mismatch   — amount inconsistent with this merchant's usual range
  8. category_anomaly    — unexpected category spike vs monthly average
  9. duplicate_attempt   — near-identical transaction within 24 hrs
 10. foreign_pattern     — amount uses non-local currency denominations
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from models.transaction import Transaction, TransactionType


# ── Signal result ─────────────────────────────────────────────────────────────

@dataclass
class FraudSignal:
    name:      str
    weight:    float      # contribution to composite score
    triggered: bool
    severity:  str        # "low" | "medium" | "high" | "critical"
    evidence:  str        # human-readable explanation
    meta:      dict = field(default_factory=dict)


# ── Context object (precomputed per-user statistics) ──────────────────────────

@dataclass
class UserContext:
    """
    Pre-aggregated per-user statistics used by all signals.
    Build once per request via build_user_context(), then reuse.
    """
    mean_amount:    float
    std_amount:     float
    merchant_stats: dict[str, dict]   # merchant_key → {mean, std, count, last_seen}
    category_monthly: dict[str, float] # category → avg monthly spend
    known_merchants:  set[str]         # merchants seen ≥ 2 times
    recent_txns:      list[Transaction]  # last 48 hours
    all_debits:       list[Transaction]


def build_user_context(transactions: list[Transaction]) -> UserContext:
    """Compute all per-user statistics needed by the signal detectors."""
    import statistics as _stats
    from collections import defaultdict
    from datetime import timedelta

    debits = [t for t in transactions if t.transaction_type == TransactionType.DEBIT]

    if not debits:
        return UserContext(
            mean_amount=0, std_amount=0,
            merchant_stats={}, category_monthly={},
            known_merchants=set(), recent_txns=[], all_debits=[],
        )

    amounts = [t.amount for t in debits]
    mean_a  = _stats.mean(amounts)
    std_a   = _stats.stdev(amounts) if len(amounts) >= 2 else mean_a * 0.5

    # Merchant stats
    merch_data: dict[str, list[float]] = defaultdict(list)
    merch_dates: dict[str, list[datetime]] = defaultdict(list)
    for t in debits:
        if t.merchant:
            key = t.merchant.strip().lower()
            merch_data[key].append(t.amount)
            merch_dates[key].append(t.date)

    merchant_stats: dict[str, dict] = {}
    for key, amts in merch_data.items():
        merchant_stats[key] = {
            "mean":      _stats.mean(amts),
            "std":       _stats.stdev(amts) if len(amts) >= 2 else _stats.mean(amts) * 0.5,
            "count":     len(amts),
            "last_seen": max(merch_dates[key]),
        }

    known_merchants = {k for k, v in merchant_stats.items() if v["count"] >= 2}

    # Category monthly averages
    from collections import defaultdict as dd
    cat_monthly: dict[str, dict[str, float]] = dd(lambda: dd(float))
    for t in debits:
        cat = t.category.value if hasattr(t.category, "value") else str(t.category)
        month = t.date.strftime("%Y-%m")
        cat_monthly[cat][month] += t.amount

    category_monthly = {
        cat: sum(monthly.values()) / max(len(monthly), 1)
        for cat, monthly in cat_monthly.items()
    }

    # Recent transactions (last 48 hours)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=48)
    recent = [
        t for t in debits
        if (t.date.replace(tzinfo=timezone.utc) if t.date.tzinfo is None else t.date) >= cutoff
    ]

    return UserContext(
        mean_amount      = mean_a,
        std_amount       = std_a,
        merchant_stats   = merchant_stats,
        category_monthly = category_monthly,
        known_merchants  = known_merchants,
        recent_txns      = recent,
        all_debits       = debits,
    )


# ── Signal implementations ────────────────────────────────────────────────────

# SIGNAL 1: Amount spike
def signal_amount_spike(txn: Transaction, ctx: UserContext) -> FraudSignal:
    """
    Flags transactions whose amount is statistically anomalous
    relative to the user's personal spending distribution.
    """
    if ctx.std_amount <= 0 or txn.transaction_type != TransactionType.DEBIT:
        return FraudSignal(
            name="amount_spike", weight=0.30, triggered=False,
            severity="low", evidence="Amount within normal range.",
        )

    z = (txn.amount - ctx.mean_amount) / ctx.std_amount

    if z >= 4.0:
        severity = "critical"
        evidence = (
            f"Amount ₹{txn.amount:,.0f} is {z:.1f}σ above your personal mean "
            f"(₹{ctx.mean_amount:,.0f}). Extreme outlier."
        )
        triggered = True
    elif z >= 3.0:
        severity = "high"
        evidence = (
            f"Amount ₹{txn.amount:,.0f} is {z:.1f}σ above mean (₹{ctx.mean_amount:,.0f}). "
            "Significantly above normal."
        )
        triggered = True
    elif z >= 2.0:
        severity = "medium"
        evidence = (
            f"Amount ₹{txn.amount:,.0f} is {z:.1f}σ above mean. Moderately elevated."
        )
        triggered = True
    else:
        severity  = "low"
        evidence  = f"Amount ₹{txn.amount:,.0f} is within normal range (z={z:.2f})."
        triggered = False

    return FraudSignal(
        name="amount_spike", weight=0.30, triggered=triggered,
        severity=severity, evidence=evidence,
        meta={"z_score": round(z, 3), "amount": txn.amount,
              "mean": round(ctx.mean_amount, 2), "std": round(ctx.std_amount, 2)},
    )


# SIGNAL 2: New merchant
def signal_new_merchant(txn: Transaction, ctx: UserContext) -> FraudSignal:
    """
    Flags transactions at merchants the user has never visited before.
    First-time merchants are statistically riskier.
    """
    if txn.transaction_type != TransactionType.DEBIT or not txn.merchant:
        return FraudSignal(
            name="new_merchant", weight=0.15, triggered=False,
            severity="low", evidence="No merchant to evaluate.",
        )

    key  = txn.merchant.strip().lower()
    is_new = key not in ctx.merchant_stats

    if is_new:
        return FraudSignal(
            name="new_merchant", weight=0.15, triggered=True,
            severity="medium",
            evidence=f"First transaction at '{txn.merchant}'. This merchant has not been seen before.",
            meta={"merchant": txn.merchant, "is_new": True},
        )
    elif key not in ctx.known_merchants:
        return FraudSignal(
            name="new_merchant", weight=0.15, triggered=True,
            severity="low",
            evidence=f"'{txn.merchant}' has only appeared once before — limited history.",
            meta={"merchant": txn.merchant, "count": ctx.merchant_stats[key]["count"]},
        )
    else:
        return FraudSignal(
            name="new_merchant", weight=0.15, triggered=False,
            severity="low",
            evidence=f"'{txn.merchant}' is a known merchant ({ctx.merchant_stats[key]['count']} visits).",
            meta={"merchant": txn.merchant, "count": ctx.merchant_stats[key]["count"]},
        )


# SIGNAL 3: Odd hour
def signal_odd_hour(txn: Transaction, _ctx: UserContext) -> FraudSignal:
    """
    Flags transactions that occur in the early hours (00:00–05:59)
    when genuine spending is rare.
    """
    dt   = txn.date.replace(tzinfo=timezone.utc) if txn.date.tzinfo is None else txn.date
    hour = dt.hour

    if 0 <= hour <= 5:
        return FraudSignal(
            name="odd_hour", weight=0.12, triggered=True,
            severity="medium",
            evidence=f"Transaction at {hour:02d}:00 UTC — unusual overnight spending window.",
            meta={"hour": hour},
        )
    return FraudSignal(
        name="odd_hour", weight=0.12, triggered=False,
        severity="low",
        evidence=f"Transaction at {hour:02d}:00 UTC — normal hours.",
        meta={"hour": hour},
    )


# SIGNAL 4: Velocity burst
def signal_velocity_burst(txn: Transaction, ctx: UserContext) -> FraudSignal:
    """
    Flags when multiple transactions occur in a very short window,
    which may indicate card skimming or account takeover.
    """
    WINDOW_MINUTES = 30
    MAX_NORMAL     = 3

    txn_dt = txn.date.replace(tzinfo=timezone.utc) if txn.date.tzinfo is None else txn.date

    from datetime import timedelta
    window_start = txn_dt - timedelta(minutes=WINDOW_MINUTES)

    burst_txns = [
        t for t in ctx.recent_txns
        if t is not txn
        and t.transaction_type == TransactionType.DEBIT
        and (t.date.replace(tzinfo=timezone.utc) if t.date.tzinfo is None else t.date) >= window_start
    ]

    count = len(burst_txns)
    if count >= MAX_NORMAL + 2:
        severity  = "critical"
        triggered = True
        evidence  = (
            f"{count + 1} transactions in {WINDOW_MINUTES} minutes — "
            "possible card compromise or automated fraud."
        )
    elif count >= MAX_NORMAL:
        severity  = "high"
        triggered = True
        evidence  = (
            f"{count + 1} transactions in {WINDOW_MINUTES} minutes — "
            "unusually high transaction velocity."
        )
    else:
        severity  = "low"
        triggered = False
        evidence  = f"{count + 1} transactions in {WINDOW_MINUTES} minutes — normal velocity."

    return FraudSignal(
        name="velocity_burst", weight=0.18, triggered=triggered,
        severity=severity, evidence=evidence,
        meta={"transactions_in_window": count + 1, "window_minutes": WINDOW_MINUTES},
    )


# SIGNAL 5: Round large amount
def signal_round_large_amount(txn: Transaction, _ctx: UserContext) -> FraudSignal:
    """
    Large round-number transfers (₹50,000 / ₹1,00,000 etc.) are a classic
    social-engineering indicator — victims are often asked to transfer
    specific round amounts.
    """
    amt = txn.amount
    if amt < 10_000:
        return FraudSignal(
            name="round_large_amount", weight=0.08, triggered=False,
            severity="low", evidence="Amount below threshold.",
        )

    is_round_1k  = amt % 1_000  == 0
    is_round_5k  = amt % 5_000  == 0
    is_round_10k = amt % 10_000 == 0

    if amt >= 50_000 and is_round_10k:
        return FraudSignal(
            name="round_large_amount", weight=0.08, triggered=True,
            severity="medium",
            evidence=f"Large round-number transfer ₹{amt:,.0f}. Common in social-engineering scams.",
            meta={"amount": amt},
        )
    elif amt >= 20_000 and is_round_5k:
        return FraudSignal(
            name="round_large_amount", weight=0.08, triggered=True,
            severity="low",
            evidence=f"Round-number transfer ₹{amt:,.0f}. Mild concern.",
            meta={"amount": amt},
        )
    return FraudSignal(
        name="round_large_amount", weight=0.08, triggered=False,
        severity="low", evidence="Amount not a suspicious round number.",
    )


# SIGNAL 6: Suspicious keywords
SUSPICIOUS_PATTERNS = [
    (r"\b(urgent|immediately|asap)\b",          "high",   0.25, "Urgency language"),
    (r"\b(lottery|prize|won|winner)\b",          "critical",0.40,"Lottery/prize scam keywords"),
    (r"\b(wire transfer|western union|moneygram)\b","high", 0.30, "Wire transfer request"),
    (r"\b(crypto|bitcoin|binance|usdt)\b",       "high",   0.20, "Cryptocurrency transfer"),
    (r"\b(offshore|cayman|panama|swiss)\b",      "high",   0.25, "Offshore account reference"),
    (r"\b(unknown|unverified|anonymous)\b",      "medium", 0.15, "Anonymous/unverified merchant"),
    (r"\b(refund|reversal|chargeback)\b",        "low",    0.10, "Refund pattern (verify legitimacy)"),
    (r"\b(advance fee|processing fee|release fee)\b","critical",0.45,"Advance fee fraud keywords"),
]

def signal_keyword_match(txn: Transaction, _ctx: UserContext) -> FraudSignal:
    """
    Scans transaction description and merchant for known fraud-related keywords.
    Multiple matches stack severity.
    """
    text = " ".join(filter(None, [
        txn.description or "",
        txn.merchant or "",
    ])).lower()

    triggered_patterns = []
    max_weight = 0.0
    max_severity = "low"
    severity_rank = {"low": 0, "medium": 1, "high": 2, "critical": 3}

    for pattern, severity, weight, label in SUSPICIOUS_PATTERNS:
        if re.search(pattern, text):
            triggered_patterns.append(label)
            if weight > max_weight:
                max_weight = weight
            if severity_rank[severity] > severity_rank[max_severity]:
                max_severity = severity

    triggered = len(triggered_patterns) > 0
    evidence  = (
        f"Matched suspicious patterns: {', '.join(triggered_patterns)}."
        if triggered_patterns
        else "No suspicious keywords found."
    )

    return FraudSignal(
        name="keyword_match", weight=max_weight if triggered else 0.0,
        triggered=triggered, severity=max_severity, evidence=evidence,
        meta={"patterns": triggered_patterns},
    )


# SIGNAL 7: Merchant amount mismatch
def signal_merchant_mismatch(txn: Transaction, ctx: UserContext) -> FraudSignal:
    """
    Flags when the amount is inconsistent with what this merchant
    normally charges — e.g., ₹50,000 at a ₹300-average coffee shop.
    """
    if not txn.merchant or txn.transaction_type != TransactionType.DEBIT:
        return FraudSignal(
            name="merchant_mismatch", weight=0.15, triggered=False,
            severity="low", evidence="No merchant history to compare.",
        )

    key   = txn.merchant.strip().lower()
    stats = ctx.merchant_stats.get(key)

    if not stats or stats["count"] < 2 or stats["std"] <= 0:
        return FraudSignal(
            name="merchant_mismatch", weight=0.15, triggered=False,
            severity="low", evidence="Insufficient merchant history.",
        )

    z = (txn.amount - stats["mean"]) / stats["std"]

    if z >= 3.5:
        return FraudSignal(
            name="merchant_mismatch", weight=0.15, triggered=True,
            severity="high",
            evidence=(
                f"₹{txn.amount:,.0f} is {z:.1f}σ above '{txn.merchant}' "
                f"average ₹{stats['mean']:,.0f}. Extremely inconsistent."
            ),
            meta={"z": round(z, 2), "merchant_mean": round(stats["mean"], 2)},
        )
    elif z >= 2.5:
        return FraudSignal(
            name="merchant_mismatch", weight=0.15, triggered=True,
            severity="medium",
            evidence=(
                f"₹{txn.amount:,.0f} is higher than usual for '{txn.merchant}' "
                f"(avg ₹{stats['mean']:,.0f})."
            ),
            meta={"z": round(z, 2), "merchant_mean": round(stats["mean"], 2)},
        )
    return FraudSignal(
        name="merchant_mismatch", weight=0.15, triggered=False,
        severity="low",
        evidence=f"Amount consistent with '{txn.merchant}' history.",
    )


# SIGNAL 8: Category anomaly
def signal_category_anomaly(txn: Transaction, ctx: UserContext) -> FraudSignal:
    """
    Flags when cumulative spending in a category this month is
    significantly above the historical monthly average.
    Only useful as a batch signal (single-transaction context is weak).
    """
    if txn.transaction_type != TransactionType.DEBIT:
        return FraudSignal(
            name="category_anomaly", weight=0.05, triggered=False,
            severity="low", evidence="Credit transaction — N/A.",
        )

    cat = txn.category.value if hasattr(txn.category, "value") else str(txn.category)
    avg_monthly = ctx.category_monthly.get(cat, 0.0)

    if avg_monthly < 100:
        return FraudSignal(
            name="category_anomaly", weight=0.05, triggered=False,
            severity="low", evidence="Insufficient category history.",
        )

    # Is this single transaction more than 3× the entire monthly average?
    if txn.amount > avg_monthly * 3:
        return FraudSignal(
            name="category_anomaly", weight=0.05, triggered=True,
            severity="medium",
            evidence=(
                f"Single {cat} transaction (₹{txn.amount:,.0f}) exceeds 3× "
                f"monthly avg spend (₹{avg_monthly:,.0f})."
            ),
            meta={"category": cat, "ratio": round(txn.amount / avg_monthly, 2)},
        )
    return FraudSignal(
        name="category_anomaly", weight=0.05, triggered=False,
        severity="low", evidence="Category spend within normal range.",
    )


# SIGNAL 9: Duplicate attempt
def signal_duplicate_attempt(txn: Transaction, ctx: UserContext) -> FraudSignal:
    """
    Detects near-identical transactions within 24 hours —
    could indicate double-charging, retry fraud, or skimming.
    """
    from datetime import timedelta

    txn_dt = txn.date.replace(tzinfo=timezone.utc) if txn.date.tzinfo is None else txn.date
    window = timedelta(hours=24)

    duplicates = []
    for other in ctx.all_debits:
        if other is txn:
            continue
        other_dt = other.date.replace(tzinfo=timezone.utc) if other.date.tzinfo is None else other.date
        if abs((txn_dt - other_dt).total_seconds()) > window.total_seconds():
            continue
        if abs(other.amount - txn.amount) / max(txn.amount, 1) > 0.01:
            continue
        other_merch = (other.merchant or "").lower()
        txn_merch   = (txn.merchant   or "").lower()
        if other_merch == txn_merch:
            duplicates.append(other)

    if len(duplicates) >= 2:
        return FraudSignal(
            name="duplicate_attempt", weight=0.20, triggered=True,
            severity="critical",
            evidence=(
                f"{len(duplicates) + 1} identical transactions "
                f"(₹{txn.amount:,.0f} at {txn.merchant}) within 24 hours — "
                "possible repeat-charge fraud."
            ),
            meta={"duplicate_count": len(duplicates)},
        )
    elif len(duplicates) == 1:
        return FraudSignal(
            name="duplicate_attempt", weight=0.20, triggered=True,
            severity="high",
            evidence=(
                f"Duplicate: same amount ₹{txn.amount:,.0f} at '{txn.merchant}' "
                "appeared twice within 24 hours."
            ),
            meta={"duplicate_count": 1},
        )
    return FraudSignal(
        name="duplicate_attempt", weight=0.20, triggered=False,
        severity="low", evidence="No duplicate transactions detected.",
    )


# SIGNAL 10: Foreign denomination pattern
FOREIGN_PATTERNS = [
    (r"\b(usd|eur|gbp|jpy|cny|aed|sgd)\b", "foreign_currency", "Foreign currency reference"),
    (r"\b\d+\.\d{2}\b",                     "decimal_amount",   "Decimal amount (foreign convention)"),
    (r"\bintl?\b|\binternational\b",         "international",    "International transaction label"),
    (r"\bforex\b|\bfx\b",                    "forex",            "Forex reference"),
]

def signal_foreign_pattern(txn: Transaction, _ctx: UserContext) -> FraudSignal:
    """
    Detects patterns suggesting a foreign or cross-border transaction
    that the user may not have initiated.
    """
    text = " ".join(filter(None, [
        txn.description or "",
        txn.merchant    or "",
    ])).lower()

    matched = []
    for pattern, key, label in FOREIGN_PATTERNS:
        if re.search(pattern, text):
            matched.append(label)

    if len(matched) >= 2:
        return FraudSignal(
            name="foreign_pattern", weight=0.12, triggered=True,
            severity="high",
            evidence=f"Multiple foreign indicators: {', '.join(matched)}.",
            meta={"patterns": matched},
        )
    elif matched:
        return FraudSignal(
            name="foreign_pattern", weight=0.12, triggered=True,
            severity="medium",
            evidence=f"Foreign transaction indicator: {matched[0]}.",
            meta={"patterns": matched},
        )
    return FraudSignal(
        name="foreign_pattern", weight=0.12, triggered=False,
        severity="low", evidence="No foreign transaction patterns.",
    )


# ── All signals registry ──────────────────────────────────────────────────────

ALL_SIGNALS = [
    signal_amount_spike,
    signal_new_merchant,
    signal_odd_hour,
    signal_velocity_burst,
    signal_round_large_amount,
    signal_keyword_match,
    signal_merchant_mismatch,
    signal_category_anomaly,
    signal_duplicate_attempt,
    signal_foreign_pattern,
]
