"""
models/financial_insight.py — Financial insights table definition.

Stores AI-generated natural-language financial insights per user, so they
can be retrieved without re-running the insight engine on every page load.

Columns
───────
Core          : insight_type, title, message, icon, severity
Context       : period_start, period_end (which data window generated this)
Metrics       : metric_key, metric_value (the number behind the insight)
State         : is_read, is_dismissed, is_actioned
Source        : source_module (analytics / health_score / predictions / …)
Priority      : priority (1-5, lower = more important)
Timestamps    : generated_at, read_at, expires_at

Relationships
─────────────
  user → User (many-to-one)
"""
from __future__ import annotations
from datetime import datetime, timezone
from enum import Enum as PyEnum
from typing import Optional, TYPE_CHECKING

from sqlalchemy import (
    Boolean, DateTime, Enum, Float, ForeignKey,
    Index, Integer, String, Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from db.session import Base

if TYPE_CHECKING:
    from models.user import User


class InsightType(str, PyEnum):
    WARNING     = "warning"     # overspending, high burn rate
    POSITIVE    = "positive"    # good savings, under budget
    TIP         = "tip"         # actionable recommendation
    NEUTRAL     = "neutral"     # informational observation
    ALERT       = "alert"       # fraud / unusual activity
    PREDICTION  = "prediction"  # forward-looking statement


class InsightSeverity(str, PyEnum):
    LOW    = "low"
    MEDIUM = "medium"
    HIGH   = "high"


class InsightSource(str, PyEnum):
    ANALYTICS      = "analytics"
    HEALTH_SCORE   = "health_score"
    SUBSCRIPTIONS  = "subscriptions"
    PREDICTIONS    = "predictions"
    FRAUD          = "fraud"
    SAVINGS        = "savings"
    PROFILE        = "profile"


class FinancialInsight(Base):
    __tablename__ = "financial_insights"

    # ── Primary key ───────────────────────────────────────────────────────────
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, index=True)

    # ── Foreign key ───────────────────────────────────────────────────────────
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # ── Classification ────────────────────────────────────────────────────────
    insight_type: Mapped[InsightType] = mapped_column(
        Enum(InsightType, name="insighttype"),
        nullable=False,
        default=InsightType.NEUTRAL,
        index=True,
    )
    severity: Mapped[InsightSeverity] = mapped_column(
        Enum(InsightSeverity, name="insightseverity"),
        nullable=False,
        default=InsightSeverity.LOW,
    )
    source_module: Mapped[InsightSource] = mapped_column(
        Enum(InsightSource, name="insightsource"),
        nullable=False,
        default=InsightSource.ANALYTICS,
    )
    priority: Mapped[int] = mapped_column(
        Integer, nullable=False, default=3,
        comment="1 (highest) to 5 (lowest) — controls dashboard sort order"
    )

    # ── Content ───────────────────────────────────────────────────────────────
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    icon: Mapped[Optional[str]] = mapped_column(
        String(10), nullable=True,
        comment="Emoji icon for UI display, e.g. '💡' or '🚨'"
    )
    action_label: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True,
        comment="CTA button text, e.g. 'Review Subscriptions'"
    )
    action_url: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True,
        comment="Relative URL the CTA button links to"
    )

    # ── Backing metric ────────────────────────────────────────────────────────
    metric_key: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True,
        comment="The metric this insight is about, e.g. 'food_spend_pct'"
    )
    metric_value: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Numeric value backing the insight"
    )
    metric_unit: Mapped[Optional[str]] = mapped_column(
        String(20), nullable=True,
        comment="Unit for display, e.g. '%', '₹', 'days'"
    )

    # ── Data window ───────────────────────────────────────────────────────────
    period_start: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
        comment="Start of the data window that generated this insight"
    )
    period_end: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
        comment="End of the data window that generated this insight"
    )
    expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
        comment="If set, insight is stale after this datetime"
    )

    # ── User interaction state ────────────────────────────────────────────────
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_dismissed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_actioned: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False,
        comment="True when user clicks the action CTA"
    )
    read_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    dismissed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ── Timestamps ────────────────────────────────────────────────────────────
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )

    # ── Relationship ──────────────────────────────────────────────────────────
    user: Mapped["User"] = relationship("User", back_populates="financial_insights")

    # ── Composite indexes ─────────────────────────────────────────────────────
    __table_args__ = (
        Index("ix_insight_user_type",     "user_id", "insight_type"),
        Index("ix_insight_user_unread",   "user_id", "is_read"),
        Index("ix_insight_user_priority", "user_id", "priority"),
    )

    # ── Helpers ───────────────────────────────────────────────────────────────
    def mark_read(self) -> None:
        self.is_read = True
        self.read_at = datetime.now(timezone.utc)

    def dismiss(self) -> None:
        self.is_dismissed = True
        self.dismissed_at = datetime.now(timezone.utc)

    @property
    def is_expired(self) -> bool:
        if self.expires_at is None:
            return False
        return datetime.now(timezone.utc) > self.expires_at

    def __repr__(self) -> str:
        return (
            f"<FinancialInsight id={self.id} type={self.insight_type.value!r} "
            f"title={self.title!r}>"
        )
