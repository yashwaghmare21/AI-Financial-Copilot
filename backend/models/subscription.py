"""
models/subscription.py — Subscription table definition.

Tracks detected or manually-added recurring payments per user.

Columns
───────
Core          : merchant, display_name, amount, currency, billing_cycle
Detection     : detection_method, first_seen_at, last_charged_at,
                next_billing_date, occurrence_count
State flags   : is_active, is_confirmed (user-verified), is_cancelled
AI metadata   : detection_confidence
Category      : mapped to Category enum for dashboard grouping
Amounts       : monthly_equivalent (normalised cost regardless of cycle)
Metadata      : logo_url, website_url, notes, category

Relationships
─────────────
  user         → User (many-to-one)
  transactions → Transaction (one-to-many, optional back-link)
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
    from models.transaction import Transaction


class BillingCycle(str, PyEnum):
    WEEKLY    = "weekly"
    MONTHLY   = "monthly"
    QUARTERLY = "quarterly"
    ANNUAL    = "annual"
    IRREGULAR = "irregular"


class DetectionMethod(str, PyEnum):
    AUTOMATIC = "automatic"   # detected by ML / rule engine
    MANUAL    = "manual"      # user added it themselves


class Subscription(Base):
    __tablename__ = "subscriptions"

    # ── Primary key ───────────────────────────────────────────────────────────
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, index=True)

    # ── Foreign key ───────────────────────────────────────────────────────────
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # ── Core subscription data ────────────────────────────────────────────────
    merchant: Mapped[str] = mapped_column(
        String(255), nullable=False, index=True,
        comment="Normalised merchant name as detected from transactions"
    )
    display_name: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True,
        comment="User-friendly name, e.g. 'Netflix Premium'"
    )
    amount: Mapped[float] = mapped_column(
        Float, nullable=False,
        comment="Per-cycle charge amount"
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    billing_cycle: Mapped[BillingCycle] = mapped_column(
        Enum(BillingCycle, name="billingcycle"), nullable=False, default=BillingCycle.MONTHLY
    )
    monthly_equivalent: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0,
        comment="Normalised monthly cost regardless of billing_cycle"
    )

    # ── Category (mirrors Transaction.Category for dashboard grouping) ────────
    category: Mapped[str] = mapped_column(
        String(50), nullable=False, default="Subscriptions",
        comment="Spending category — typically Subscriptions or Entertainment"
    )

    # ── Detection metadata ────────────────────────────────────────────────────
    detection_method: Mapped[DetectionMethod] = mapped_column(
        Enum(DetectionMethod, name="detectionmethod"),
        nullable=False,
        default=DetectionMethod.AUTOMATIC,
    )
    detection_confidence: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0,
        comment="0.0–1.0 confidence score from detection engine"
    )
    occurrence_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1,
        comment="Number of times this recurring charge has been observed"
    )

    # ── Billing timeline ──────────────────────────────────────────────────────
    first_seen_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
        comment="Date of the first detected charge"
    )
    last_charged_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True,
        comment="Date of the most recent charge"
    )
    next_billing_date: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
        comment="Predicted next charge date based on billing_cycle"
    )

    # ── State flags ───────────────────────────────────────────────────────────
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True,
        comment="False when user marks it as cancelled"
    )
    is_confirmed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False,
        comment="True when user explicitly confirms this subscription"
    )
    is_cancelled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ── Rich metadata ─────────────────────────────────────────────────────────
    logo_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    website_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ── Timestamps ────────────────────────────────────────────────────────────
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    # ── Relationships ─────────────────────────────────────────────────────────
    user: Mapped["User"] = relationship("User", back_populates="subscriptions")
    transactions: Mapped[list["Transaction"]] = relationship(
        "Transaction",
        back_populates="subscription",
        foreign_keys="Transaction.subscription_id",
        lazy="select",
    )

    # ── Composite indexes ─────────────────────────────────────────────────────
    __table_args__ = (
        Index("ix_sub_user_merchant",  "user_id", "merchant"),
        Index("ix_sub_user_active",    "user_id", "is_active"),
        Index("ix_sub_next_billing",   "user_id", "next_billing_date"),
    )

    # ── Helpers ───────────────────────────────────────────────────────────────
    def calculate_monthly_equivalent(self) -> float:
        """Compute normalised monthly cost from amount + billing_cycle."""
        multipliers = {
            BillingCycle.WEEKLY:    4.33,
            BillingCycle.MONTHLY:   1.0,
            BillingCycle.QUARTERLY: 1 / 3,
            BillingCycle.ANNUAL:    1 / 12,
            BillingCycle.IRREGULAR: 1.0,
        }
        return round(self.amount * multipliers.get(self.billing_cycle, 1.0), 2)

    def cancel(self) -> None:
        self.is_active    = False
        self.is_cancelled = True
        self.cancelled_at = datetime.now(timezone.utc)

    def __repr__(self) -> str:
        return (
            f"<Subscription id={self.id} merchant={self.merchant!r} "
            f"amount={self.amount} cycle={self.billing_cycle.value!r}>"
        )
