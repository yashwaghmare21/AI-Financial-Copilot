"""
models/login_attempt.py — Login attempt audit trail for brute-force protection.

Each failed login attempt is recorded. The auth middleware checks the
recent failure count before processing any login request and rejects
further attempts once the threshold is exceeded.

Columns
───────
  email       — attempted email (may not exist in users table)
  ip_address  — client IP address
  user_agent  — browser/client UA string
  success     — True for successful logins, False for failures
  failure_reason — "invalid_credentials" | "account_disabled" | "locked_out"
  attempted_at   — when the attempt occurred
"""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Boolean, DateTime, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from db.session import Base


class LoginAttempt(Base):
    __tablename__ = "login_attempts"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)

    email: Mapped[str] = mapped_column(
        String(255), nullable=False, index=True
    )
    ip_address: Mapped[Optional[str]] = mapped_column(
        String(45), nullable=True, index=True
    )
    user_agent: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    failure_reason: Mapped[Optional[str]] = mapped_column(
        String(50), nullable=True,
        comment="invalid_credentials | account_disabled | locked_out"
    )

    attempted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )

    __table_args__ = (
        Index("ix_la_email_time",  "email",      "attempted_at"),
        Index("ix_la_ip_time",     "ip_address", "attempted_at"),
        Index("ix_la_email_fail",  "email",      "success"),
    )

    def __repr__(self) -> str:
        return (
            f"<LoginAttempt email={self.email!r} "
            f"success={self.success} at={self.attempted_at}>"
        )
