"""
models/transaction.py — Transaction table definition.

Columns
───────
Core            : date, description, merchant, amount, currency
Classification  : category (enum), transaction_type (debit/credit),
                  sub_category (free-text refinement)
AI metadata     : ai_confidence, classification_method, is_subscription,
                  fraud_score, fraud_flags (JSON)
Source tracking : source (csv / sms / manual / api), raw_sms, reference_id
Context         : notes, tags (CSV string), balance_after
Timestamps      : created_at, updated_at

Relationships
─────────────
  user         → User (many-to-one)
  subscription → Subscription (optional many-to-one)
"""
from __future__ import annotations
from datetime import datetime, timezone
from enum import Enum as PyEnum
from typing import Optional, TYPE_CHECKING

from sqlalchemy import (
    Boolean, DateTime, Enum, Float, ForeignKey,
    Index, String, Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from db.session import Base

if TYPE_CHECKING:
    from models.user import User
    from models.subscription import Subscription


# ── Enumerations ──────────────────────────────────────────────────────────────

class TransactionType(str, PyEnum):
    DEBIT  = "debit"
    CREDIT = "credit"


class Category(str, PyEnum):
    FOOD          = "Food"
    SHOPPING      = "Shopping"
    TRAVEL        = "Travel"
    BILLS         = "Bills"
    ENTERTAINMENT = "Entertainment"
    TRANSFERS     = "Transfers"
    SUBSCRIPTIONS = "Subscriptions"
    HEALTH        = "Health"
    EDUCATION     = "Education"
    OTHER         = "Other"


class TransactionSource(str, PyEnum):
    CSV    = "csv"
    SMS    = "sms"
    MANUAL = "manual"
    API    = "api"


class ClassificationMethod(str, PyEnum):
    RULE_BASED = "rule_based"
    ML_MODEL   = "ml_model"
    MANUAL     = "manual"
    DEFAULT    = "default"


# ── ORM Model ─────────────────────────────────────────────────────────────────

class Transaction(Base):
    __tablename__ = "transactions"

    # ── Primary key ───────────────────────────────────────────────────────────
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, index=True)

    # ── Foreign keys ──────────────────────────────────────────────────────────
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    subscription_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("subscriptions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="Set when this transaction is linked to a detected subscription",
    )

    # ── Core transaction data ─────────────────────────────────────────────────
    date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    merchant: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), nullable=False, default="INR"
    )
    transaction_type: Mapped[TransactionType] = mapped_column(
        Enum(TransactionType, name="transactiontype"), nullable=False
    )
    balance_after: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Running account balance after this transaction, if known"
    )

    # ── Classification ────────────────────────────────────────────────────────
    category: Mapped[Category] = mapped_column(
        Enum(Category, name="category"),
        nullable=False,
        default=Category.OTHER,
        index=True,
    )
    sub_category: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True,
        comment="Free-text refinement, e.g. 'Grocery' under Food"
    )
    ai_confidence: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0,
        comment="0.0–1.0 classification confidence from AI model"
    )
    classification_method: Mapped[ClassificationMethod] = mapped_column(
        Enum(ClassificationMethod, name="classificationmethod"),
        nullable=False,
        default=ClassificationMethod.DEFAULT,
    )

    # ── Subscription & fraud flags ────────────────────────────────────────────
    is_subscription: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    fraud_score: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0,
        comment="0.0–1.0 fraud risk score (≥0.5 = flagged)"
    )
    fraud_flags: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True,
        comment="JSON array of triggered fraud signal names"
    )
    is_flagged: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False,
        comment="True when fraud_score >= 0.5"
    )

    # ── Source & reference ────────────────────────────────────────────────────
    source: Mapped[TransactionSource] = mapped_column(
        Enum(TransactionSource, name="transactionsource"),
        nullable=False,
        default=TransactionSource.MANUAL,
    )
    reference_id: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True,
        comment="External reference / UTR number from bank statement"
    )
    raw_sms: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True,
        comment="Original SMS text when source=sms"
    )

    # ── User annotations ──────────────────────────────────────────────────────
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    tags: Mapped[Optional[str]] = mapped_column(
        String(500), nullable=True,
        comment="Comma-separated user-defined tags, e.g. 'work,reimbursable'"
    )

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
    user: Mapped["User"] = relationship("User", back_populates="transactions")
    subscription: Mapped[Optional["Subscription"]] = relationship(
        "Subscription", back_populates="transactions", foreign_keys=[subscription_id]
    )

    # ── Composite indexes for common query patterns ───────────────────────────
    __table_args__ = (
        Index("ix_txn_user_date",     "user_id", "date"),
        Index("ix_txn_user_category", "user_id", "category"),
        Index("ix_txn_user_merchant", "user_id", "merchant"),
        Index("ix_txn_flagged",       "user_id", "is_flagged"),
    )

    # ── Helpers ───────────────────────────────────────────────────────────────
    @property
    def tag_list(self) -> list[str]:
        """Return tags as a Python list."""
        if not self.tags:
            return []
        return [t.strip() for t in self.tags.split(",") if t.strip()]

    def __repr__(self) -> str:
        return (
            f"<Transaction id={self.id} amount={self.amount} "
            f"category={self.category.value!r} type={self.transaction_type.value!r}>"
        )
