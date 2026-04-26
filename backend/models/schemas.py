"""
models/schemas.py — Pydantic v2 request/response schemas for all 5 domain tables.

Structure
─────────
  Auth          : UserSignup, UserLogin, TokenResponse, UserProfile, UserProfileUpdate
  Transaction   : TransactionCreate, TransactionUpdate, TransactionOut, TransactionPage
  Subscription  : SubscriptionCreate, SubscriptionUpdate, SubscriptionOut
  Insight       : InsightOut, InsightMarkRead
  Prediction    : PredictionOut, BalancePredictionPoint
  Analytics     : CategoryBreakdown, MonthlyTrend, AnalyticsSummary
  Health score  : HealthScoreResponse
  AI Assistant  : ChatMessage, ChatRequest, ChatResponse
"""
from __future__ import annotations
from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field


# ── Shared config ─────────────────────────────────────────────────────────────

class _OrmBase(BaseModel):
    """All response schemas inherit this to enable from_attributes mode."""
    model_config = ConfigDict(from_attributes=True)


# ════════════════════════════════════════════════════════════════════════════
# AUTH
# ════════════════════════════════════════════════════════════════════════════

class UserSignup(BaseModel):
    email: EmailStr
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=8, max_length=128)
    full_name: Optional[str] = Field(default=None, max_length=200)
    monthly_income: float = Field(default=0.0, ge=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    savings_goal: float = Field(default=0.0, ge=0)
    timezone: str = Field(default="Asia/Kolkata", max_length=50)


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: int
    username: str


class UserProfile(_OrmBase):
    id: int
    email: str
    username: str
    full_name: Optional[str]
    avatar_url: Optional[str]
    monthly_income: float
    currency: str
    savings_goal: float
    profile_type: Optional[str]
    timezone: str
    is_active: bool
    is_verified: bool
    created_at: datetime
    updated_at: datetime
    last_login_at: Optional[datetime]


class UserProfileUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=200)
    monthly_income: Optional[float] = Field(default=None, ge=0)
    currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    savings_goal: Optional[float] = Field(default=None, ge=0)
    timezone: Optional[str] = Field(default=None, max_length=50)
    avatar_url: Optional[str] = Field(default=None, max_length=500)
    notification_prefs: Optional[str] = None   # raw JSON string


# ════════════════════════════════════════════════════════════════════════════
# TRANSACTIONS
# ════════════════════════════════════════════════════════════════════════════

class TransactionCreate(BaseModel):
    date: datetime
    description: str = Field(min_length=1, max_length=1000)
    merchant: Optional[str] = Field(default=None, max_length=255)
    amount: float = Field(gt=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    transaction_type: str = Field(pattern="^(debit|credit)$")
    category: Optional[str] = Field(
        default=None,
        description="If omitted, the AI classifier will assign a category"
    )
    sub_category: Optional[str] = Field(default=None, max_length=100)
    balance_after: Optional[float] = None
    notes: Optional[str] = None
    tags: Optional[str] = Field(
        default=None, max_length=500,
        description="Comma-separated tags, e.g. 'work,reimbursable'"
    )
    reference_id: Optional[str] = Field(default=None, max_length=100)
    source: str = Field(default="manual", pattern="^(csv|sms|manual|api)$")
    raw_sms: Optional[str] = None


class TransactionUpdate(BaseModel):
    description: Optional[str] = Field(default=None, max_length=1000)
    merchant: Optional[str] = Field(default=None, max_length=255)
    amount: Optional[float] = Field(default=None, gt=0)
    category: Optional[str] = None
    sub_category: Optional[str] = Field(default=None, max_length=100)
    notes: Optional[str] = None
    tags: Optional[str] = Field(default=None, max_length=500)
    is_subscription: Optional[bool] = None


class TransactionOut(_OrmBase):
    id: int
    user_id: int
    date: datetime
    description: str
    merchant: Optional[str]
    amount: float
    currency: str
    transaction_type: str
    balance_after: Optional[float]
    category: str
    sub_category: Optional[str]
    ai_confidence: float
    classification_method: str
    is_subscription: bool
    fraud_score: float
    fraud_flags: Optional[str]
    is_flagged: bool
    source: str
    reference_id: Optional[str]
    notes: Optional[str]
    tags: Optional[str]
    subscription_id: Optional[int]
    created_at: datetime
    updated_at: datetime


class TransactionPage(BaseModel):
    """Paginated transaction list with metadata."""
    items: list[TransactionOut]
    total: int
    page: int
    page_size: int
    has_next: bool


# ════════════════════════════════════════════════════════════════════════════
# SUBSCRIPTIONS
# ════════════════════════════════════════════════════════════════════════════

class SubscriptionCreate(BaseModel):
    merchant: str = Field(min_length=1, max_length=255)
    display_name: Optional[str] = Field(default=None, max_length=255)
    amount: float = Field(gt=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    billing_cycle: str = Field(
        default="monthly",
        pattern="^(weekly|monthly|quarterly|annual|irregular)$"
    )
    category: str = Field(default="Subscriptions", max_length=50)
    logo_url: Optional[str] = Field(default=None, max_length=500)
    website_url: Optional[str] = Field(default=None, max_length=500)
    notes: Optional[str] = None


class SubscriptionUpdate(BaseModel):
    display_name: Optional[str] = Field(default=None, max_length=255)
    amount: Optional[float] = Field(default=None, gt=0)
    billing_cycle: Optional[str] = Field(
        default=None,
        pattern="^(weekly|monthly|quarterly|annual|irregular)$"
    )
    is_active: Optional[bool] = None
    is_confirmed: Optional[bool] = None
    notes: Optional[str] = None
    logo_url: Optional[str] = Field(default=None, max_length=500)


class SubscriptionOut(_OrmBase):
    id: int
    user_id: int
    merchant: str
    display_name: Optional[str]
    amount: float
    currency: str
    billing_cycle: str
    monthly_equivalent: float
    category: str
    detection_method: str
    detection_confidence: float
    occurrence_count: int
    first_seen_at: Optional[datetime]
    last_charged_at: Optional[datetime]
    next_billing_date: Optional[datetime]
    is_active: bool
    is_confirmed: bool
    is_cancelled: bool
    cancelled_at: Optional[datetime]
    logo_url: Optional[str]
    website_url: Optional[str]
    notes: Optional[str]
    created_at: datetime
    updated_at: datetime


class SubscriptionSummary(BaseModel):
    """Aggregate statistics across all subscriptions."""
    total_subscriptions: int
    active_count: int
    total_monthly_cost: float
    currency: str
    top_category: str
    items: list[SubscriptionOut]


# ════════════════════════════════════════════════════════════════════════════
# FINANCIAL INSIGHTS
# ════════════════════════════════════════════════════════════════════════════

class InsightOut(_OrmBase):
    id: int
    user_id: int
    insight_type: str
    severity: str
    source_module: str
    priority: int
    title: str
    message: str
    icon: Optional[str]
    action_label: Optional[str]
    action_url: Optional[str]
    metric_key: Optional[str]
    metric_value: Optional[float]
    metric_unit: Optional[str]
    period_start: Optional[datetime]
    period_end: Optional[datetime]
    expires_at: Optional[datetime]
    is_read: bool
    is_dismissed: bool
    is_actioned: bool
    read_at: Optional[datetime]
    dismissed_at: Optional[datetime]
    generated_at: datetime


class InsightMarkRead(BaseModel):
    insight_ids: list[int] = Field(min_length=1)


class InsightDismiss(BaseModel):
    insight_id: int


# ════════════════════════════════════════════════════════════════════════════
# PREDICTIONS
# ════════════════════════════════════════════════════════════════════════════

class BalancePredictionPoint(BaseModel):
    """Single daily forecast point."""
    date: str
    predicted_balance: float
    lower_bound: float
    upper_bound: float


class PredictionOut(_OrmBase):
    id: int
    user_id: int
    model_type: str
    status: str
    horizon_days: int
    currency: str
    training_records: int
    training_start: Optional[datetime]
    training_end: Optional[datetime]
    current_balance: Optional[float]
    predicted_end_balance: Optional[float]
    min_balance: Optional[float]
    max_balance: Optional[float]
    avg_daily_spend: Optional[float]
    confidence_interval: float
    is_valid: bool
    error_message: Optional[str]
    expires_at: Optional[datetime]
    mae: Optional[float]
    mape: Optional[float]
    created_at: datetime
    completed_at: Optional[datetime]
    # Parsed forecast points (not a DB column — populated manually in routes)
    forecast_points: list[BalancePredictionPoint] = []


# ════════════════════════════════════════════════════════════════════════════
# ANALYTICS
# ════════════════════════════════════════════════════════════════════════════

class CategoryBreakdown(BaseModel):
    category: str
    total: float
    count: int
    percentage: float


class MonthlyTrend(BaseModel):
    month: str           # "2024-01"
    total_spent: float
    total_income: float
    net: float


class MerchantStat(BaseModel):
    merchant: str
    total: float
    transaction_count: int


class AnalyticsSummary(BaseModel):
    total_spent: float
    total_income: float
    net_balance: float
    top_category: str
    transaction_count: int
    avg_transaction_amount: float
    category_breakdown: list[CategoryBreakdown]
    monthly_trends: list[MonthlyTrend]
    top_merchants: list[MerchantStat]


# ════════════════════════════════════════════════════════════════════════════
# HEALTH SCORE
# ════════════════════════════════════════════════════════════════════════════

class HealthScoreBreakdown(BaseModel):
    savings_score:       float
    subscription_score:  float
    volatility_score:    float
    debt_score:          float


class HealthScoreResponse(BaseModel):
    score:               int       # 0–100
    grade:               str       # A / B / C / D / F
    savings_ratio:       float
    subscription_burden: float
    spending_volatility: float
    breakdown:           HealthScoreBreakdown
    suggestions:         list[str]
    computed_at:         datetime


# ── Full health report (new engine) ──────────────────────────────────────────

class DimensionOut(BaseModel):
    """One scored dimension in the full health report."""
    key:         str
    name:        str
    raw_score:   float
    max_score:   float
    ratio:       float
    grade:       str
    status:      str
    value:       float
    value_label: str
    signals:     list[str]
    benchmark:   Optional[float]


class ImprovementActionOut(BaseModel):
    priority:       int
    dimension:      str
    title:          str
    description:    str
    potential_gain: float
    effort:         str
    icon:           str


class MonthlyHealthSnapshotOut(BaseModel):
    month:        str
    label:        str
    score:        int
    grade:        str
    total_spent:  float
    total_income: float
    savings_rate: float


class FullHealthReportOut(BaseModel):
    """Complete health report from the 8-dimension engine."""
    score:               int
    grade:               str
    status:              str
    percentile:          int
    dimensions:          list[DimensionOut]
    strongest:           str
    weakest:             str
    total_spent:         float
    total_income:        float
    net_balance:         float
    savings_amount:      float
    avg_monthly_spend:   float
    effective_income:    float
    improvement_actions: list[ImprovementActionOut]
    monthly_trend:       list[MonthlyHealthSnapshotOut]
    charts:              dict
    computed_at:         datetime
    data_quality:        str
    months_of_data:      int
    transaction_count:   int


# ════════════════════════════════════════════════════════════════════════════
# AI ASSISTANT
# ════════════════════════════════════════════════════════════════════════════

class ChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    history: list[ChatMessage] = Field(default=[], max_length=20)


class ChatResponse(BaseModel):
    reply: str
    sources: list[str] = []    # analytics modules queried to build context


# ════════════════════════════════════════════════════════════════════════════
# GENERIC RESPONSES
# ════════════════════════════════════════════════════════════════════════════

class MessageResponse(BaseModel):
    message: str


class ErrorResponse(BaseModel):
    error: str
    message: str
    detail: Optional[str] = None
    errors: Optional[list[dict[str, Any]]] = None


# ════════════════════════════════════════════════════════════════════════════
# UPLOAD
# ════════════════════════════════════════════════════════════════════════════

class UploadErrorDetail(BaseModel):
    row:    int
    reason: str


class UploadResult(BaseModel):
    """Rich result returned after processing a bank statement upload."""
    # File metadata
    filename:        str
    bank_detected:   str
    file_size_bytes: int

    # Volume metrics
    total_rows:      int
    parsed_rows:     int
    inserted:        int
    duplicates_csv:  int
    duplicates_db:   int
    skipped:         int

    # Financial summary
    total_debit:     float
    total_credit:    float
    currency:        str
    date_range:      Optional[tuple[str, str]]

    # Classification
    auto_classified:   int
    manual_classified: int
    avg_confidence:    float

    # Fraud
    flagged_count:   int

    # Timing + errors
    processing_ms:   int
    parse_errors:    list[UploadErrorDetail] = []

    # Convenience computed fields
    @property
    def success_rate(self) -> float:
        if self.total_rows == 0:
            return 0.0
        return round(self.inserted / self.total_rows * 100, 1)


class UploadHistoryItem(_OrmBase):
    """Summary row for the upload history list."""
    id:             int
    filename:       str
    bank_detected:  str
    inserted:       int
    skipped:        int
    total_debit:    float
    total_credit:   float
    uploaded_at:    datetime
