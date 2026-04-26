"""
services/insight_engine/models.py

Insight data classes used across all generators.

InsightCard  — a single generated insight (never persisted here; used in memory)
InsightBatch — collection returned by the engine
SpendingProfile — user financial persona derived from transaction patterns
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


# ── Insight type constants (mirrors InsightType enum) ─────────────────────────
TYPE_WARNING    = "warning"
TYPE_POSITIVE   = "positive"
TYPE_TIP        = "tip"
TYPE_NEUTRAL    = "neutral"
TYPE_ALERT      = "alert"
TYPE_PREDICTION = "prediction"
TYPE_MILESTONE  = "milestone"

SEVERITY_LOW    = "low"
SEVERITY_MEDIUM = "medium"
SEVERITY_HIGH   = "high"

SOURCE_ANALYTICS     = "analytics"
SOURCE_HEALTH        = "health_score"
SOURCE_SUBSCRIPTIONS = "subscriptions"
SOURCE_PREDICTIONS   = "predictions"
SOURCE_FRAUD         = "fraud"
SOURCE_SAVINGS       = "savings"
SOURCE_PROFILE       = "profile"
SOURCE_BEHAVIOUR     = "behaviour"


@dataclass
class InsightCard:
    """
    One generated financial insight ready for display or DB persistence.
    """
    # Classification
    insight_type:  str         # warning | positive | tip | neutral | alert | prediction | milestone
    severity:      str         # low | medium | high
    source_module: str         # which generator produced this
    priority:      int         # 1–5 (1 = most important, show first)

    # Display
    title:         str
    message:       str
    icon:          str

    # Action (optional CTA)
    action_label:  Optional[str] = None
    action_url:    Optional[str] = None

    # Metric backing this insight (for trend charts)
    metric_key:    Optional[str]   = None
    metric_value:  Optional[float] = None
    metric_unit:   Optional[str]   = None

    # Expiry (None = never expires)
    ttl_days:      Optional[int] = 7

    # Deduplication key — same key = don't re-insert if already active
    dedup_key:     Optional[str] = None


@dataclass
class InsightBatch:
    """Collection of insights returned by the engine."""
    insights:      list[InsightCard]
    generated_at:  datetime
    profile:       "SpendingProfile"
    data_window:   str              # human-readable data window description
    total:         int = 0
    by_type:       dict[str, int] = field(default_factory=dict)
    by_severity:   dict[str, int] = field(default_factory=dict)

    def __post_init__(self):
        self.total = len(self.insights)
        for card in self.insights:
            self.by_type[card.insight_type]    = self.by_type.get(card.insight_type, 0) + 1
            self.by_severity[card.severity] = self.by_severity.get(card.severity, 0) + 1


@dataclass
class SpendingProfile:
    """
    User's financial persona derived from transaction patterns.
    Used to personalise insight language and recommendations.
    """
    persona:           str      # "saver" | "balanced" | "lifestyle" | "impulsive" | "unknown"
    savings_rate:      float    # 0–1
    top_category:      Optional[str]
    is_over_budget:    bool
    monthly_income:    float
    avg_monthly_spend: float
    months_of_data:    int
    has_subscriptions: bool
    subscription_pct:  float    # subscriptions as % of income

    @property
    def first_name_placeholder(self) -> str:
        """Used in message templates before the user's real name is injected."""
        return "you"

    @property
    def is_saver(self) -> bool:
        return self.savings_rate >= 0.20

    @property
    def is_lifestyle_spender(self) -> bool:
        return self.top_category in ("Entertainment", "Shopping", "Travel")

    @property
    def currency(self) -> str:
        return "₹"

    def fmt(self, amount: float) -> str:
        """Format currency amount with Indian number formatting."""
        if amount >= 100_000:
            return f"{self.currency}{amount / 100_000:.1f}L"
        if amount >= 1_000:
            return f"{self.currency}{amount:,.0f}"
        return f"{self.currency}{amount:.0f}"
