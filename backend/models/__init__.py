"""
models/__init__.py — Central registry: import all models so SQLAlchemy
and Alembic can discover them via Base.metadata.
"""
from models.user import User
from models.transaction import Transaction, TransactionType, Category, TransactionSource, ClassificationMethod
from models.subscription import Subscription, BillingCycle, DetectionMethod
from models.financial_insight import FinancialInsight, InsightType, InsightSeverity, InsightSource
from models.prediction import Prediction, ModelType, PredictionStatus
from models.refresh_token import RefreshToken
from models.login_attempt import LoginAttempt

__all__ = [
    "User", "Transaction", "Subscription", "FinancialInsight",
    "Prediction", "RefreshToken", "LoginAttempt",
    "TransactionType", "Category", "TransactionSource", "ClassificationMethod",
    "BillingCycle", "DetectionMethod",
    "InsightType", "InsightSeverity", "InsightSource",
    "ModelType", "PredictionStatus",
]
