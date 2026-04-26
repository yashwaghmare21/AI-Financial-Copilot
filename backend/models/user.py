"""
models/user.py — User table definition.

Columns
───────
Core identity   : email, username, hashed_password, full_name
Financials      : monthly_income, currency, savings_goal
Profile         : profile_type (Saver / Balanced / Lifestyle / Impulsive),
                  avatar_url, timezone
Auth flags      : is_active, is_verified
Timestamps      : created_at, updated_at (auto-updated)

Relationships (all cascade delete-orphan)
─────────────────────────────────────────
  transactions       → Transaction
  subscriptions      → Subscription
  financial_insights → FinancialInsight
  predictions        → Prediction
"""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Optional, TYPE_CHECKING

from sqlalchemy import String, Boolean, DateTime, Float, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from db.session import Base

if TYPE_CHECKING:
    from models.transaction import Transaction
    from models.subscription import Subscription
    from models.financial_insight import FinancialInsight
    from models.prediction import Prediction
    from models.refresh_token import RefreshToken


class User(Base):
    __tablename__ = "users"

    # ── Identity ──────────────────────────────────────────────────────────────
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, index=True)
    email: Mapped[str] = mapped_column(
        String(255), unique=True, index=True, nullable=False
    )
    username: Mapped[str] = mapped_column(
        String(100), unique=True, index=True, nullable=False
    )
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    avatar_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    # ── Financial profile ─────────────────────────────────────────────────────
    monthly_income: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    currency: Mapped[str] = mapped_column(
        String(3), nullable=False, default="INR",
        comment="ISO 4217 currency code — INR, USD, EUR …"
    )
    savings_goal: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0,
        comment="Target monthly savings amount in the user's currency"
    )
    profile_type: Mapped[Optional[str]] = mapped_column(
        String(30), nullable=True,
        comment="ML-assigned type: saver | balanced | lifestyle | impulsive"
    )

    # ── Preferences ───────────────────────────────────────────────────────────
    timezone: Mapped[str] = mapped_column(
        String(50), nullable=False, default="Asia/Kolkata"
    )
    notification_prefs: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True,
        comment="JSON blob of notification preferences"
    )

    # ── Auth flags ────────────────────────────────────────────────────────────
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    failed_login_count: Mapped[int] = mapped_column(
        default=0, nullable=False,
        comment="Consecutive failed login attempts — reset on successful login"
    )
    locked_until: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
        comment="Account locked from logging in until this datetime"
    )
    email_verify_token: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, index=True,
        comment="One-time token for email verification flow"
    )
    password_reset_token: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, index=True,
        comment="One-time token for password reset flow"
    )
    password_reset_expires: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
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
    last_login_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ── Relationships ─────────────────────────────────────────────────────────
    transactions: Mapped[list["Transaction"]] = relationship(
        "Transaction",
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="select",
        order_by="Transaction.date.desc()",
    )
    subscriptions: Mapped[list["Subscription"]] = relationship(
        "Subscription",
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="select",
    )
    financial_insights: Mapped[list["FinancialInsight"]] = relationship(
        "FinancialInsight",
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="select",
        order_by="FinancialInsight.generated_at.desc()",
    )
    predictions: Mapped[list["Prediction"]] = relationship(
        "Prediction",
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="select",
        order_by="Prediction.created_at.desc()",
    )
    refresh_tokens: Mapped[list["RefreshToken"]] = relationship(
        "RefreshToken",
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="select",
    )

    # ── Helpers ───────────────────────────────────────────────────────────────
    @property
    def is_locked(self) -> bool:
        """True when the account is temporarily locked due to failed login attempts."""
        if self.locked_until is None:
            return False
        return datetime.now(timezone.utc) < self.locked_until

    def touch(self) -> None:
        """Manually bump updated_at (useful before flush in service layer)."""
        self.updated_at = datetime.now(timezone.utc)

    def __repr__(self) -> str:
        return f"<User id={self.id} username={self.username!r} email={self.email!r}>"
