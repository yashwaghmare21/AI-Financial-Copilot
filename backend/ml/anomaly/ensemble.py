"""
ml/anomaly/ensemble.py — Ensemble fraud scoring.

Two scoring layers are combined:
  Layer 1 (Rule + Statistical) — weighted sum of triggered signals
  Layer 2 (Isolation Forest)   — unsupervised ML anomaly score
                                 Only applied when ≥ 30 transactions available.

Final composite score:
  if ML available:  0.65 × rule_score + 0.35 × ml_score
  else:             1.00 × rule_score

Exported
────────
  FraudResult           — per-transaction verdict
  score_single(txn, ctx, iforest) → FraudResult
  score_batch(transactions)       → list[FraudResult]
  IsolationForestModel.fit(txns)  → IsolationForestModel
  IsolationForestModel.score(txn) → float  (0–1, higher = more anomalous)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from models.transaction import Transaction, TransactionType
from ml.anomaly.signals import (
    FraudSignal, UserContext, build_user_context, ALL_SIGNALS,
)


# ── Verdict data class ────────────────────────────────────────────────────────

@dataclass
class FraudResult:
    """Complete fraud analysis verdict for one transaction."""
    transaction_id:    Optional[int]
    amount:            float
    merchant:          Optional[str]
    date:              str

    # Scores
    rule_score:        float    # 0–1 from signal ensemble
    ml_score:          float    # 0–1 from Isolation Forest (0 if unavailable)
    composite_score:   float    # final weighted combination
    ml_available:      bool

    # Risk classification
    risk_level:        str      # "none" | "low" | "medium" | "high" | "critical"
    is_flagged:        bool
    confidence:        float    # how confident we are in the flag

    # Signal breakdown
    signals:           list[FraudSignal]
    triggered_signals: list[str]   # names of triggered signals

    # Narrative
    primary_reason:    str
    all_evidence:      list[str]

    # For DB persistence
    flags_json:        str     # JSON array of triggered signal names


# ── Risk level mapping ────────────────────────────────────────────────────────

def _risk_level(score: float) -> str:
    if score >= 0.80: return "critical"
    if score >= 0.60: return "high"
    if score >= 0.40: return "medium"
    if score >= 0.20: return "low"
    return "none"


def _flag_threshold(score: float) -> bool:
    return score >= 0.50


# ── Isolation Forest wrapper ──────────────────────────────────────────────────

class IsolationForestModel:
    """
    Lightweight Isolation Forest wrapper.

    Features used:
      - amount (log-scaled)
      - hour of day
      - day of week
      - amount normalised by personal mean
      - is_new_merchant flag

    Requires sklearn. Gracefully unavailable if not installed.
    """

    MIN_SAMPLES = 30    # minimum transactions needed to fit

    def __init__(self):
        self._model   = None
        self._fitted  = False
        self._context: Optional[UserContext] = None

    def fit(self, transactions: list[Transaction], ctx: UserContext) -> "IsolationForestModel":
        """Fit the model on transaction features. Returns self."""
        debits = [t for t in transactions if t.transaction_type == TransactionType.DEBIT]
        if len(debits) < self.MIN_SAMPLES:
            return self

        try:
            import numpy as np
            from sklearn.ensemble import IsolationForest
            from sklearn.preprocessing import StandardScaler

            X = self._featurize(debits, ctx)
            if X is None or len(X) < self.MIN_SAMPLES:
                return self

            self._scaler = StandardScaler()
            X_scaled = self._scaler.fit_transform(X)

            self._model = IsolationForest(
                n_estimators     = 100,
                contamination    = 0.05,    # assume ~5% anomalies
                random_state     = 42,
                max_samples      = min(256, len(X)),
            )
            self._model.fit(X_scaled)
            self._fitted  = True
            self._context = ctx
        except ImportError:
            pass   # sklearn not available
        except Exception:
            pass   # any fitting error → fallback gracefully

        return self

    def score(self, txn: Transaction) -> float:
        """
        Return anomaly score in [0, 1] (higher = more anomalous).
        Returns 0.0 if model is not fitted or feature extraction fails.
        """
        if not self._fitted or self._model is None or self._context is None:
            return 0.0
        try:
            import numpy as np
            features = self._featurize_one(txn, self._context)
            if features is None:
                return 0.0

            X_scaled = self._scaler.transform([features])
            # decision_function: negative = anomaly; normalise to [0, 1]
            raw = float(self._model.decision_function(X_scaled)[0])
            # Map: very negative (anomalous) → 1.0; positive (normal) → 0.0
            score = max(0.0, min(1.0, (-raw + 0.5)))
            return round(score, 4)
        except Exception:
            return 0.0

    @property
    def is_available(self) -> bool:
        return self._fitted

    # ── Feature extraction ────────────────────────────────────────────────────

    def _featurize(self, transactions: list[Transaction], ctx: UserContext):
        """Extract feature matrix from all transactions."""
        try:
            rows = []
            for t in transactions:
                f = self._featurize_one(t, ctx)
                if f is not None:
                    rows.append(f)
            if not rows:
                return None
            import numpy as np
            return np.array(rows, dtype=float)
        except Exception:
            return None

    def _featurize_one(self, txn: Transaction, ctx: UserContext):
        """Extract feature vector for a single transaction."""
        try:
            import math
            from datetime import timezone

            dt   = txn.date.replace(tzinfo=timezone.utc) if txn.date.tzinfo is None else txn.date
            hour = dt.hour
            dow  = dt.weekday()

            # Log-scaled amount
            log_amount = math.log1p(txn.amount)

            # Amount relative to personal mean
            amt_ratio = txn.amount / max(ctx.mean_amount, 1.0)

            # Merchant familiarity: 0=unknown, 1=seen once, 2=known
            key = (txn.merchant or "").strip().lower()
            if key not in ctx.merchant_stats:
                merch_fam = 0.0
            elif key not in ctx.known_merchants:
                merch_fam = 1.0
            else:
                merch_fam = 2.0

            # Merchant amount deviation (z-score)
            stats = ctx.merchant_stats.get(key)
            if stats and stats["std"] > 0:
                merch_z = (txn.amount - stats["mean"]) / stats["std"]
            else:
                merch_z = 0.0

            return [log_amount, hour, dow, amt_ratio, merch_fam, merch_z]
        except Exception:
            return None


# ── Ensemble scoring ──────────────────────────────────────────────────────────

def score_single(
    txn:      Transaction,
    ctx:      UserContext,
    iforest:  Optional[IsolationForestModel] = None,
) -> FraudResult:
    """
    Score a single transaction.

    Parameters
    ──────────
    txn     : the transaction to score
    ctx     : pre-computed user context (call build_user_context() once per batch)
    iforest : fitted IsolationForestModel (optional, improves accuracy)
    """
    # Run all signals
    signals      = [sig(txn, ctx) for sig in ALL_SIGNALS]
    triggered    = [s for s in signals if s.triggered]
    triggered_names = [s.name for s in triggered]

    # Rule score: weighted sum of triggered signal weights
    rule_score = min(1.0, sum(s.weight for s in triggered))

    # ML score
    ml_score    = iforest.score(txn) if iforest and iforest.is_available else 0.0
    ml_available = iforest.is_available if iforest else False

    # Composite
    if ml_available and ml_score > 0:
        composite = round(0.65 * rule_score + 0.35 * ml_score, 4)
    else:
        composite = round(rule_score, 4)

    risk     = _risk_level(composite)
    flagged  = _flag_threshold(composite)

    # Narrative
    if triggered:
        # Sort triggered signals by weight desc
        top_signals = sorted(triggered, key=lambda s: -s.weight)
        primary     = top_signals[0].evidence
        all_evidence = [s.evidence for s in triggered]
    else:
        primary     = "No fraud signals detected."
        all_evidence = ["No fraud signals detected."]

    # Confidence: higher when more signals agree, lower when only ML flags
    if len(triggered) >= 3:
        confidence = min(0.97, 0.60 + len(triggered) * 0.07)
    elif len(triggered) >= 1:
        confidence = 0.55 + len(triggered) * 0.07
    else:
        confidence = 0.90 if composite < 0.20 else 0.40

    import json
    dt_str = str(txn.date.date()) if hasattr(txn.date, "date") else str(txn.date)

    return FraudResult(
        transaction_id    = getattr(txn, "id", None),
        amount            = txn.amount,
        merchant          = txn.merchant,
        date              = dt_str,
        rule_score        = round(rule_score, 4),
        ml_score          = round(ml_score,   4),
        composite_score   = composite,
        ml_available      = ml_available,
        risk_level        = risk,
        is_flagged        = flagged,
        confidence        = round(confidence, 3),
        signals           = signals,
        triggered_signals = triggered_names,
        primary_reason    = primary,
        all_evidence      = all_evidence,
        flags_json        = json.dumps(triggered_names),
    )


def score_batch(transactions: list[Transaction]) -> list[FraudResult]:
    """
    Score all transactions in one pass.
    Builds the user context and Isolation Forest model once,
    then scores each transaction.
    """
    if not transactions:
        return []

    ctx     = build_user_context(transactions)
    iforest = IsolationForestModel().fit(transactions, ctx)

    results: list[FraudResult] = []
    for txn in transactions:
        result = score_single(txn, ctx, iforest)
        results.append(result)

    return results
