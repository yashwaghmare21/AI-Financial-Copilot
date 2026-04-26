"""
models/refresh_token.py — Persisted refresh tokens table.

Stores one row per active refresh token so that:
  • Token rotation can be enforced (each refresh issues a new token
    and invalidates the old one)
  • All sessions can be listed per user (devices list)
  • Individual or bulk revocation is possible
  • Suspicious reuse of a rotated token is detectable

Columns
───────
  jti         — JWT ID, matches the `jti` claim in the token
  user_id     — owner
  token_hash  — SHA-256 of the raw token (for audit; never store raw token)
  user_agent  — browser/app from the login request headers
  ip_address  — client IP at login time
  is_revoked  — set True on logout or rotation
  expires_at  — mirrors the token's `exp` claim
  created_at  — when the session was created (= login time)
  last_used_at — updated on each successful refresh
"""
from __future__ import annotations
import hashlib
from datetime import datetime, timezone
from typing import Optional, TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from db.session import Base

if TYPE_CHECKING:
    from models.user import User


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    # ── Primary key ───────────────────────────────────────────────────────────
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)

    # ── Foreign key ───────────────────────────────────────────────────────────
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # ── Token identity ────────────────────────────────────────────────────────
    jti: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True,
        comment="JWT ID claim — unique per token"
    )
    token_hash: Mapped[str] = mapped_column(
        String(64), nullable=False,
        comment="SHA-256 hex digest of the raw refresh token"
    )

    # ── Session context ───────────────────────────────────────────────────────
    user_agent: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True,
        comment="User-Agent header at login time"
    )
    ip_address: Mapped[Optional[str]] = mapped_column(
        String(45), nullable=True,
        comment="IPv4 or IPv6 address (max 45 chars for IPv6)"
    )
    device_label: Mapped[Optional[str]] = mapped_column(
        String(200), nullable=True,
        comment="Human-readable device label, e.g. 'Chrome on macOS'"
    )

    # ── State ─────────────────────────────────────────────────────────────────
    is_revoked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, index=True
    )
    revoked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoke_reason: Mapped[Optional[str]] = mapped_column(
        String(100), nullable=True,
        comment="logout | rotation | admin | password_change | deactivation"
    )

    # ── Expiry ────────────────────────────────────────────────────────────────
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )

    # ── Timestamps ────────────────────────────────────────────────────────────
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    last_used_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ── Relationship ──────────────────────────────────────────────────────────
    user: Mapped["User"] = relationship("User", back_populates="refresh_tokens")

    # ── Composite indexes ─────────────────────────────────────────────────────
    __table_args__ = (
        Index("ix_rt_user_active", "user_id", "is_revoked"),
        Index("ix_rt_expires",     "expires_at"),
    )

    # ── Helpers ───────────────────────────────────────────────────────────────
    @staticmethod
    def hash_token(raw_token: str) -> str:
        """Return SHA-256 hex digest of the raw token string."""
        return hashlib.sha256(raw_token.encode()).hexdigest()

    def revoke(self, reason: str = "logout") -> None:
        self.is_revoked   = True
        self.revoked_at   = datetime.now(timezone.utc)
        self.revoke_reason = reason

    def touch(self) -> None:
        """Update last_used_at on successful use."""
        self.last_used_at = datetime.now(timezone.utc)

    @property
    def is_expired(self) -> bool:
        return datetime.now(timezone.utc) > self.expires_at

    @property
    def is_valid(self) -> bool:
        return not self.is_revoked and not self.is_expired

    def __repr__(self) -> str:
        return (
            f"<RefreshToken id={self.id} user_id={self.user_id} "
            f"revoked={self.is_revoked} expires={self.expires_at.date()}>"
        )
