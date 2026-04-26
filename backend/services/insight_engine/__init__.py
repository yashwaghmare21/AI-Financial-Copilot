"""
services/insight_engine — Natural language financial insight generation.

Public API
──────────
  from services.insight_engine import InsightEngine, InsightBatch, InsightCard
  engine = InsightEngine(transactions, monthly_income=85000)
  batch  = engine.generate()
"""
from services.insight_engine.engine import InsightEngine
from services.insight_engine.models import InsightCard, InsightBatch, SpendingProfile

__all__ = ["InsightEngine", "InsightCard", "InsightBatch", "SpendingProfile"]
