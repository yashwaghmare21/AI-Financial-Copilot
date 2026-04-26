"""
models/prediction.py — Balance predictions table definition.

Stores the output of Prophet (or fallback linear) forecasts so results
can be served instantly without re-running the model on every request.

Each row represents a single forecast run; the daily data points are
stored as a JSON blob in `forecast_data`.

Columns
───────
Core         : model_type, horizon_days, currency
Input stats  : training_records, training_start, training_end
Outputs      : forecast_data (JSON), summary statistics
              (predicted_end_balance, min_balance, max_balance)
Validity     : is_valid, generated_at, expires_at
Errors       : error_message (if model failed)
Accuracy     : mae, mape (filled in once actuals are available)

Relationships
─────────────
  user → User (many-to-one)
"""
from __future__ import annotations
from datetime import datetime, timezone
from enum import Enum as PyEnum
from typing import Optional, TYPE_CHECKING
import json

from sqlalchemy import (
    Boolean, DateTime, Enum, Float, ForeignKey,
    Index, Integer, String, Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from db.session import Base

if TYPE_CHECKING:
    from models.user import User


class ModelType(str, PyEnum):
    PROPHET        = "prophet"
    LINEAR_TREND   = "linear_trend"   # fallback when data < 14 days
    ARIMA          = "arima"          # future extension slot


class PredictionStatus(str, PyEnum):
    PENDING   = "pending"
    COMPLETED = "completed"
    FAILED    = "failed"
    EXPIRED   = "expired"


class Prediction(Base):
    __tablename__ = "predictions"

    # ── Primary key ───────────────────────────────────────────────────────────
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, index=True)

    # ── Foreign key ───────────────────────────────────────────────────────────
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # ── Model metadata ────────────────────────────────────────────────────────
    model_type: Mapped[ModelType] = mapped_column(
        Enum(ModelType, name="modeltype"),
        nullable=False,
        default=ModelType.PROPHET,
    )
    status: Mapped[PredictionStatus] = mapped_column(
        Enum(PredictionStatus, name="predictionstatus"),
        nullable=False,
        default=PredictionStatus.PENDING,
        index=True,
    )
    horizon_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=30,
        comment="Number of days forecasted (30 or 60)"
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")

    # ── Training window ───────────────────────────────────────────────────────
    training_records: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0,
        comment="Number of transactions used to train the model"
    )
    training_start: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
        comment="Earliest transaction date used in training"
    )
    training_end: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
        comment="Most recent transaction date used in training"
    )

    # ── Forecast data (JSON blob) ─────────────────────────────────────────────
    forecast_data: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True,
        comment=(
            "JSON array of daily forecast points: "
            "[{date, predicted_balance, lower_bound, upper_bound}, ...]"
        )
    )

    # ── Summary statistics ────────────────────────────────────────────────────
    current_balance: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Balance at the start of the forecast window"
    )
    predicted_end_balance: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Predicted balance at end of horizon"
    )
    min_balance: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Lowest predicted balance in the horizon (for overdraft warnings)"
    )
    max_balance: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Highest predicted balance in the horizon"
    )
    avg_daily_spend: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Average daily debit amount from training window"
    )

    # ── Confidence interval width ─────────────────────────────────────────────
    confidence_interval: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.80,
        comment="Prophet interval_width parameter (0.80 = 80% CI)"
    )

    # ── Validity ──────────────────────────────────────────────────────────────
    is_valid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    error_message: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True,
        comment="Populated when status=failed"
    )
    expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True,
        comment="Predictions are stale after this datetime; trigger re-run"
    )

    # ── Accuracy tracking (back-filled once actuals arrive) ───────────────────
    mae: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Mean Absolute Error vs actuals (populated retrospectively)"
    )
    mape: Mapped[Optional[float]] = mapped_column(
        Float, nullable=True,
        comment="Mean Absolute Percentage Error vs actuals"
    )

    # ── Timestamps ────────────────────────────────────────────────────────────
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # ── Relationship ──────────────────────────────────────────────────────────
    user: Mapped["User"] = relationship("User", back_populates="predictions")

    # ── Composite indexes ─────────────────────────────────────────────────────
    __table_args__ = (
        Index("ix_pred_user_status",  "user_id", "status"),
        Index("ix_pred_user_created", "user_id", "created_at"),
    )

    # ── Helpers ───────────────────────────────────────────────────────────────
    def get_forecast_points(self) -> list[dict]:
        """Deserialise forecast_data JSON into a Python list."""
        if not self.forecast_data:
            return []
        try:
            return json.loads(self.forecast_data)
        except (json.JSONDecodeError, TypeError):
            return []

    def set_forecast_points(self, points: list[dict]) -> None:
        """Serialise and store forecast points."""
        self.forecast_data = json.dumps(points)
        if points:
            balances = [p["predicted_balance"] for p in points]
            self.predicted_end_balance = balances[-1]
            self.min_balance           = min(balances)
            self.max_balance           = max(balances)

    def mark_complete(self) -> None:
        self.status       = PredictionStatus.COMPLETED
        self.completed_at = datetime.now(timezone.utc)

    def mark_failed(self, reason: str) -> None:
        self.status        = PredictionStatus.FAILED
        self.is_valid      = False
        self.error_message = reason
        self.completed_at  = datetime.now(timezone.utc)

    @property
    def is_expired(self) -> bool:
        if self.expires_at is None:
            return False
        return datetime.now(timezone.utc) > self.expires_at

    def __repr__(self) -> str:
        return (
            f"<Prediction id={self.id} model={self.model_type.value!r} "
            f"horizon={self.horizon_days}d status={self.status.value!r}>"
        )
