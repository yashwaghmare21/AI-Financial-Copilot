"""
services/subscription_engine/detector.py

Orchestrates the full subscription detection pipeline over a list of
Transaction objects.

Pipeline
────────
  1. Group debit transactions by normalised merchant name
  2. Filter out merchants with < MIN_OCCURRENCES transactions
  3. Compute gap sequence between consecutive charges
  4. Run CycleDetector to identify billing cycle
  5. Score amount consistency
  6. Compute composite confidence
  7. Predict next billing date
  8. Detect churn
  9. Return list[DetectedSubscription] sorted by monthly cost

Exported
────────
  detect_all(transactions)           → list[DetectedSubscription]
  detect_for_merchant(txns)          → DetectedSubscription | None
  DetectedSubscription               (dataclass)
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from models.transaction import Transaction, TransactionType
from services.subscription_engine.patterns import (
    CycleResult,
    CYCLE_MULTIPLIERS,
    amount_consistency,
    classify_gaps,
    detect_cycle,
    score_periodicity,
)
from services.subscription_engine.predictor import (
    ChurnResult,
    detect_churn,
    days_until_next_charge,
    predict_next_billing,
)


# ── Configuration ─────────────────────────────────────────────────────────────

MIN_OCCURRENCES      = 2      # minimum transactions to consider a subscription
MAX_AMOUNT_VARIANCE  = 0.60   # max/min ratio cap — more than this = not a subscription
MIN_CONFIDENCE       = 0.50   # minimum composite confidence to emit a result
MAX_SINGLE_AMOUNT    = 500_000  # sanity cap — large one-off payments are not subscriptions


# ── Known subscription services for enrichment ────────────────────────────────

KNOWN_SERVICES: dict[str, dict] = {
    "netflix":        {"category": "Entertainment", "logo": "🎬", "website": "https://netflix.com"},
    "spotify":        {"category": "Entertainment", "logo": "🎵", "website": "https://spotify.com"},
    "amazon prime":   {"category": "Entertainment", "logo": "📦", "website": "https://primevideo.com"},
    "hotstar":        {"category": "Entertainment", "logo": "⭐", "website": "https://hotstar.com"},
    "youtube":        {"category": "Entertainment", "logo": "▶️",  "website": "https://youtube.com"},
    "apple music":    {"category": "Entertainment", "logo": "🍎", "website": "https://music.apple.com"},
    "zee5":           {"category": "Entertainment", "logo": "📺", "website": "https://zee5.com"},
    "sonyliv":        {"category": "Entertainment", "logo": "📺", "website": "https://sonyliv.com"},
    "gaana":          {"category": "Entertainment", "logo": "🎶", "website": "https://gaana.com"},
    "jio saavn":      {"category": "Entertainment", "logo": "🎶", "website": "https://jiosaavn.com"},
    "adobe":          {"category": "Subscriptions", "logo": "🎨", "website": "https://adobe.com"},
    "microsoft 365":  {"category": "Subscriptions", "logo": "💼", "website": "https://microsoft.com"},
    "google one":     {"category": "Subscriptions", "logo": "☁️",  "website": "https://one.google.com"},
    "dropbox":        {"category": "Subscriptions", "logo": "📁", "website": "https://dropbox.com"},
    "nordvpn":        {"category": "Subscriptions", "logo": "🔒", "website": "https://nordvpn.com"},
    "grammarly":      {"category": "Subscriptions", "logo": "✍️",  "website": "https://grammarly.com"},
    "canva":          {"category": "Subscriptions", "logo": "🖼️",  "website": "https://canva.com"},
    "github":         {"category": "Subscriptions", "logo": "🐙", "website": "https://github.com"},
    "zoom":           {"category": "Subscriptions", "logo": "📹", "website": "https://zoom.us"},
    "slack":          {"category": "Subscriptions", "logo": "💬", "website": "https://slack.com"},
    "linkedin":       {"category": "Subscriptions", "logo": "💼", "website": "https://linkedin.com"},
    "cult.fit":       {"category": "Health",        "logo": "💪", "website": "https://cult.fit"},
    "gym":            {"category": "Health",        "logo": "🏋️",  "website": None},
    "jio":            {"category": "Bills",         "logo": "📱", "website": "https://jio.com"},
    "airtel":         {"category": "Bills",         "logo": "📡", "website": "https://airtel.in"},
    "vodafone":       {"category": "Bills",         "logo": "📱", "website": "https://vodafone.in"},
    "bsnl":           {"category": "Bills",         "logo": "📞", "website": "https://bsnl.in"},
    "tata sky":       {"category": "Bills",         "logo": "📡", "website": "https://tataplay.com"},
    "hathway":        {"category": "Bills",         "logo": "🌐", "website": "https://hathway.net"},
    "act fibernet":   {"category": "Bills",         "logo": "🌐", "website": "https://actcorp.in"},
    "coursera":       {"category": "Education",     "logo": "📚", "website": "https://coursera.org"},
    "udemy":          {"category": "Education",     "logo": "🎓", "website": "https://udemy.com"},
    "unacademy":      {"category": "Education",     "logo": "📖", "website": "https://unacademy.com"},
    "byjus":          {"category": "Education",     "logo": "📐", "website": "https://byjus.com"},
}


# ── Data classes ──────────────────────────────────────────────────────────────

@dataclass
class DetectedSubscription:
    """A fully analysed recurring payment detected from transaction history."""

    # Identity
    merchant:           str
    display_name:       str
    normalised_key:     str                    # lowercase key used for grouping

    # Billing details
    cycle:              str                    # weekly | biweekly | monthly | quarterly | annual
    avg_amount:         float
    min_amount:         float
    max_amount:         float
    monthly_equivalent: float                  # normalised to monthly cost
    currency:           str

    # Detection quality
    occurrence_count:   int
    confidence:         float                  # composite 0–1
    periodicity_score:  float                  # gap regularity
    amount_consistency: float                  # amount regularity
    gap_stats:          dict                   # mean, std, cv, etc.

    # Timeline
    first_seen:         datetime
    last_charged:       datetime
    next_billing_date:  Optional[datetime]
    days_until_charge:  Optional[int]

    # Churn
    churn:              ChurnResult

    # Transaction refs
    transaction_ids:    list[int] = field(default_factory=list)

    # Category / enrichment
    category:           str = "Subscriptions"
    logo_emoji:         Optional[str] = None
    website_url:        Optional[str] = None
    is_known_service:   bool = False


# ── Normalisation helpers ─────────────────────────────────────────────────────

def _normalise_merchant(merchant: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace."""
    s = merchant.lower().strip()
    s = re.sub(r"[^\w\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _enrich(normalised: str) -> dict:
    """Look up known-service metadata for a merchant."""
    for key, data in KNOWN_SERVICES.items():
        if key in normalised or normalised in key:
            return {**data, "is_known_service": True}
    return {"category": "Subscriptions", "logo": None, "website": None, "is_known_service": False}


def _compute_confidence(
    cycle:        Optional[CycleResult],
    periodicity:  float,
    amount_cons:  float,
    n:            int,
    is_known:     bool,
) -> float:
    """
    Composite confidence score combining multiple signals.

    Weights
    ───────
    - Cycle detection confidence : 0.40
    - Gap periodicity score      : 0.25
    - Amount consistency         : 0.20
    - Occurrence count bonus     : 0.10
    - Known service bonus        : 0.05
    """
    cycle_conf  = cycle.confidence if cycle else 0.0
    occ_bonus   = min(0.10, (n - 2) * 0.025)    # +2.5% per extra occurrence, max 10%
    known_bonus = 0.05 if is_known else 0.0

    score = (
        cycle_conf  * 0.40
        + periodicity * 0.25
        + amount_cons * 0.20
        + occ_bonus
        + known_bonus
    )
    return round(min(score, 0.99), 3)


# ── Single-merchant analysis ──────────────────────────────────────────────────

def detect_for_merchant(
    transactions: list[Transaction],
    currency:     str = "INR",
) -> Optional[DetectedSubscription]:
    """
    Analyse a list of same-merchant transactions and return a
    DetectedSubscription if a recurring pattern is detected.

    Returns None if:
    - Fewer than MIN_OCCURRENCES transactions
    - No periodic cycle detected
    - Composite confidence below MIN_CONFIDENCE
    - Amount variance too high (likely one-off purchases)
    """
    debits = [
        t for t in transactions
        if t.transaction_type == TransactionType.DEBIT
    ]

    if len(debits) < MIN_OCCURRENCES:
        return None

    # Filter out transactions with amounts above sanity cap
    debits = [t for t in debits if t.amount <= MAX_SINGLE_AMOUNT]
    if len(debits) < MIN_OCCURRENCES:
        return None

    sorted_txns = sorted(debits, key=lambda t: t.date)
    amounts     = [t.amount for t in sorted_txns]

    # Amount variance check
    if min(amounts) > 0 and max(amounts) / min(amounts) > MAX_AMOUNT_VARIANCE * 2:
        return None

    # Gap computation
    gaps = [
        (sorted_txns[i + 1].date - sorted_txns[i].date).days
        for i in range(len(sorted_txns) - 1)
    ]

    if not gaps:
        return None

    # Analyse gaps
    gap_stats   = classify_gaps(gaps)
    cycle       = gap_stats.cycle
    periodicity = score_periodicity(gaps)
    amt_cons    = amount_consistency(amounts)

    if cycle is None:
        return None

    # Use the original (non-normalised) merchant name from the most recent transaction
    merchant_raw  = sorted_txns[-1].merchant or sorted_txns[0].merchant or "Unknown"
    normalised    = _normalise_merchant(merchant_raw)
    enrichment    = _enrich(normalised)

    is_known  = enrichment["is_known_service"]
    confidence = _compute_confidence(cycle, periodicity, amt_cons, len(debits), is_known)

    if confidence < MIN_CONFIDENCE:
        return None

    avg_amount   = sum(amounts) / len(amounts)
    monthly_eq   = avg_amount * cycle.monthly_multiplier
    last_charged = sorted_txns[-1].date
    next_date    = predict_next_billing(last_charged, cycle.cycle, cycle.avg_gap)
    days_left    = days_until_next_charge(last_charged, cycle.cycle, cycle.avg_gap)
    churn        = detect_churn(last_charged, cycle.cycle, cycle.avg_gap)

    return DetectedSubscription(
        merchant           = merchant_raw,
        display_name       = merchant_raw,
        normalised_key     = normalised,
        cycle              = cycle.cycle,
        avg_amount         = round(avg_amount, 2),
        min_amount         = round(min(amounts), 2),
        max_amount         = round(max(amounts), 2),
        monthly_equivalent = round(monthly_eq, 2),
        currency           = currency,
        occurrence_count   = len(debits),
        confidence         = confidence,
        periodicity_score  = periodicity,
        amount_consistency = amt_cons,
        gap_stats          = {
            "mean":    gap_stats.mean,
            "median":  gap_stats.median,
            "std":     gap_stats.std,
            "cv":      gap_stats.cv,
            "min":     gap_stats.min_gap,
            "max":     gap_stats.max_gap,
            "outliers":gap_stats.outlier_count,
            "n":       gap_stats.n,
        },
        first_seen         = sorted_txns[0].date,
        last_charged       = last_charged,
        next_billing_date  = next_date,
        days_until_charge  = days_left,
        churn              = churn,
        transaction_ids    = [t.id for t in sorted_txns if hasattr(t, "id") and t.id],
        category           = enrichment.get("category", "Subscriptions"),
        logo_emoji         = enrichment.get("logo"),
        website_url        = enrichment.get("website"),
        is_known_service   = is_known,
    )


# ── Batch detection ───────────────────────────────────────────────────────────

def detect_all(
    transactions: list[Transaction],
    currency:     str = "INR",
    min_confidence: float = MIN_CONFIDENCE,
) -> list[DetectedSubscription]:
    """
    Run subscription detection over all transactions.

    1. Groups transactions by normalised merchant name
    2. Runs detect_for_merchant() on each group
    3. Returns results filtered by min_confidence, sorted by monthly cost

    Parameters
    ──────────
    transactions   : all user transactions (not pre-filtered)
    currency       : user's display currency
    min_confidence : override minimum confidence threshold

    Returns
    ───────
    list[DetectedSubscription] sorted by monthly_equivalent descending
    """
    # Group by normalised merchant key
    merchant_groups: dict[str, list[Transaction]] = defaultdict(list)
    for txn in transactions:
        if txn.transaction_type == TransactionType.DEBIT and txn.merchant:
            key = _normalise_merchant(txn.merchant)
            if key:
                merchant_groups[key].append(txn)

    results: list[DetectedSubscription] = []
    for group in merchant_groups.values():
        det = detect_for_merchant(group, currency=currency)
        if det and det.confidence >= min_confidence:
            results.append(det)

    # Sort by monthly cost descending, then confidence
    return sorted(results, key=lambda d: (-d.monthly_equivalent, -d.confidence))
