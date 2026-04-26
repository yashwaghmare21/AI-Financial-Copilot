"""
services/analytics_engine — Modular analytics computation layer.

Modules
───────
  aggregator   — category totals, monthly trends, merchant stats
  comparator   — period-over-period delta calculations
  charts       — transforms aggregates into chart-ready JSON
  engine       — public facade: AnalyticsEngine class

Public API
──────────
  from services.analytics_engine import AnalyticsEngine
  engine = AnalyticsEngine(transactions, monthly_income, currency)
  result = engine.compute(date_from, date_to)
"""
from services.analytics_engine.engine import AnalyticsEngine

__all__ = ["AnalyticsEngine"]
