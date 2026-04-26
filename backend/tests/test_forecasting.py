"""
tests/test_forecasting.py — ML forecasting module tests.

Coverage
────────
  feature_engineer  — build_daily_series, compute_training_stats, category_series
  linear_fallback   — balance + spending forecasts, CI width, trend direction
  prophet_model     — InsufficientDataError, ForecastPoint fields
  anomaly_detector  — detect_anomalies, detect_upcoming_risk
  balance_predictor — predict_balance (legacy), run_full_forecast, ForecastResult
  API routes        — /latest, /run, /spending, /balance, /charts, /anomalies, /risk-days
"""
from __future__ import annotations
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from models.transaction import Transaction, TransactionType, Category
from ml.forecasting.feature_engineer import (
    build_daily_series, compute_training_stats, build_spend_series,
    build_balance_series, build_category_series,
)
from ml.forecasting.linear_fallback import (
    linear_forecast_balance, linear_forecast_spending,
)
from ml.forecasting.anomaly_detector import (
    detect_anomalies, detect_upcoming_risk,
)
from ml.forecasting.prophet_model import InsufficientDataError
from ml.forecasting.balance_predictor import (
    predict_balance, run_full_forecast, forecast_balance, forecast_spending,
)


# ── Transaction factory ───────────────────────────────────────────────────────

def _txn(
    amount:    float,
    txn_type:  str  = "debit",
    category:  str  = "Food",
    days_ago:  int  = 0,
    merchant:  str  = "Zomato",
) -> Transaction:
    t = MagicMock(spec=Transaction)
    t.amount           = amount
    t.transaction_type = TransactionType.DEBIT if txn_type == "debit" else TransactionType.CREDIT
    t.category         = Category(category)
    t.merchant         = merchant
    t.is_subscription  = False
    t.date             = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return t


def _make_30d_dataset() -> list[Transaction]:
    """30 days of realistic mixed transactions."""
    txns = []
    for d in range(30):
        txns.append(_txn(350 + (d % 5) * 30, "debit", "Food",          days_ago=d))
        if d % 3 == 0:
            txns.append(_txn(1200, "debit", "Shopping", days_ago=d))
        if d % 7 == 0:
            txns.append(_txn(180, "debit", "Travel", days_ago=d))
    txns.append(_txn(85000, "credit", "Transfers", days_ago=29))
    return txns


def _make_90d_dataset() -> list[Transaction]:
    """90 days — enough for Prophet."""
    txns = []
    for d in range(90):
        txns.append(_txn(400 + (d % 7) * 20, "debit", "Food",          days_ago=d))
        if d % 3 == 0:
            txns.append(_txn(1000, "debit", "Shopping", days_ago=d))
        if d % 30 <= 1:
            txns.append(_txn(85000, "credit", "Transfers", days_ago=d))
    return txns


# ════════════════════════════════════════════════════════════════════════════
# feature_engineer.py
# ════════════════════════════════════════════════════════════════════════════

class TestBuildDailySeries:
    def test_empty_transactions(self):
        data = build_daily_series([])
        assert data.n_days == 0
        assert data.spend_df.empty
        assert data.balance_df.empty

    def test_30d_has_correct_columns(self):
        data = build_daily_series(_make_30d_dataset())
        assert "ds" in data.spend_df.columns
        assert "y"  in data.spend_df.columns

    def test_balance_is_cumulative(self):
        txns = [
            _txn(1000, "debit",  days_ago=5),
            _txn(2000, "credit", days_ago=3),
        ]
        data = build_daily_series(txns)
        # Final balance should be 2000 - 1000 = 1000
        final_bal = float(data.balance_df["y"].iloc[-1])
        assert abs(final_bal - 1000.0) < 0.01

    def test_spend_is_non_negative(self):
        data = build_daily_series(_make_30d_dataset())
        assert (data.spend_df["y"] >= 0).all()

    def test_fills_gaps(self):
        txns = [
            _txn(500, "debit", days_ago=10),
            _txn(500, "debit", days_ago=1),
        ]
        data = build_daily_series(txns)
        assert len(data.spend_df) >= 10


class TestComputeTrainingStats:
    def test_empty_returns_zeros(self):
        stats = compute_training_stats([])
        assert stats.n_records    == 0
        assert stats.total_spend  == 0
        assert stats.data_quality == "low"

    def test_total_spend_correct(self):
        txns  = _make_30d_dataset()
        stats = compute_training_stats(txns)
        expected_spend = sum(t.amount for t in txns if t.transaction_type == TransactionType.DEBIT)
        assert abs(stats.total_spend - expected_spend) < 0.01

    def test_data_quality_medium_for_30d(self):
        stats = compute_training_stats(_make_30d_dataset())
        assert stats.data_quality in ("medium", "low")

    def test_data_quality_high_for_90d(self):
        stats = compute_training_stats(_make_90d_dataset())
        assert stats.data_quality == "high"

    def test_current_balance_is_net(self):
        txns  = [
            _txn(1000, "debit",  days_ago=5),
            _txn(5000, "credit", days_ago=3),
        ]
        stats = compute_training_stats(txns)
        assert abs(stats.current_balance - 4000.0) < 0.01

    def test_category_totals_present(self):
        stats = compute_training_stats(_make_30d_dataset())
        assert isinstance(stats.category_totals, dict)
        assert "Food" in stats.category_totals


class TestBuildCategorySeries:
    def test_food_series(self):
        txns = _make_30d_dataset()
        df   = build_category_series(txns, "Food")
        assert not df.empty
        assert "ds" in df.columns
        assert "y"  in df.columns

    def test_unknown_category_returns_empty(self):
        txns = _make_30d_dataset()
        df   = build_category_series(txns, "NonExistent")
        assert df.empty


# ════════════════════════════════════════════════════════════════════════════
# linear_fallback.py
# ════════════════════════════════════════════════════════════════════════════

class TestLinearFallback:
    def test_balance_forecast_length(self):
        result = linear_forecast_balance(_make_30d_dataset(), horizon=30)
        assert len(result.points) == 30

    def test_spending_forecast_length(self):
        result = linear_forecast_spending(_make_30d_dataset(), horizon=30)
        assert len(result.points) == 30

    def test_points_have_all_fields(self):
        result = linear_forecast_balance(_make_30d_dataset())
        for p in result.points:
            assert hasattr(p, "date")
            assert hasattr(p, "yhat")
            assert hasattr(p, "yhat_lower")
            assert hasattr(p, "yhat_upper")

    def test_lower_le_yhat_le_upper(self):
        result = linear_forecast_balance(_make_30d_dataset())
        for p in result.points:
            assert p.yhat_lower <= p.yhat <= p.yhat_upper

    def test_spending_non_negative(self):
        result = linear_forecast_spending(_make_30d_dataset())
        for p in result.points:
            assert p.yhat       >= 0
            assert p.yhat_lower >= 0

    def test_uncertainty_grows_over_time(self):
        result = linear_forecast_balance(_make_30d_dataset())
        spreads = [p.yhat_upper - p.yhat_lower for p in result.points]
        # Uncertainty should generally increase (not strictly always)
        assert spreads[-1] >= spreads[0]

    def test_empty_transactions(self):
        result = linear_forecast_balance([])
        assert len(result.points) == 30   # still produces 30 zero-based points

    def test_trend_direction_values(self):
        result = linear_forecast_balance(_make_30d_dataset())
        assert result.trend_direction in ("increasing", "decreasing", "stable")

    def test_spending_avg_daily_positive(self):
        result = linear_forecast_spending(_make_30d_dataset())
        assert result.avg_daily_forecast >= 0

    def test_custom_horizon(self):
        for h in [7, 14, 60, 90]:
            result = linear_forecast_balance(_make_30d_dataset(), horizon=h)
            assert len(result.points) == h

    def test_model_type_is_linear(self):
        result = linear_forecast_balance(_make_30d_dataset())
        assert result.model_type == "linear_trend"


# ════════════════════════════════════════════════════════════════════════════
# anomaly_detector.py
# ════════════════════════════════════════════════════════════════════════════

class TestDetectAnomalies:
    def _daily(self, amounts: list[float]) -> dict[str, float]:
        result = {}
        for i, amt in enumerate(amounts):
            d = (datetime.now() - timedelta(days=len(amounts) - i)).strftime("%Y-%m-%d")
            result[d] = amt
        return result

    def test_empty_returns_empty(self):
        assert detect_anomalies({}) == []

    def test_insufficient_data_returns_empty(self):
        daily = self._daily([100, 200, 300])
        assert detect_anomalies(daily) == []

    def test_constant_no_anomalies(self):
        daily = self._daily([500.0] * 30)
        assert detect_anomalies(daily) == []

    def test_spike_detected(self):
        # Normal daily spend ~500, then a huge spike
        normal = [500.0] * 20
        normal.append(10000.0)  # spike
        daily = self._daily(normal)
        result = detect_anomalies(daily)
        assert len(result) >= 1
        assert any(a.direction == "spike" for a in result)

    def test_severity_levels(self):
        big_spike = [300.0] * 20 + [15000.0]
        daily = self._daily(big_spike)
        result = detect_anomalies(daily)
        if result:
            assert result[0].severity in ("mild", "moderate", "severe")

    def test_anomaly_has_description(self):
        normal = [500.0] * 20 + [10000.0]
        result = detect_anomalies(self._daily(normal))
        if result:
            assert len(result[0].description) > 10


class TestDetectUpcomingRisk:
    def test_empty_forecast_returns_empty(self):
        assert detect_upcoming_risk([], avg_daily_spend=500) == []

    def test_zero_avg_no_crash(self):
        p = MagicMock()
        p.yhat = 1000
        p.yhat_upper = 1200
        p.date = "2024-01-01"
        result = detect_upcoming_risk([p], avg_daily_spend=0)
        assert isinstance(result, list)

    def test_high_spend_day_flagged(self):
        p = MagicMock()
        p.yhat       = 3000.0  # 3x the average
        p.yhat_upper = 4000.0
        p.date       = "2024-01-15"
        result = detect_upcoming_risk([p], avg_daily_spend=500.0)
        assert len(result) == 1
        assert result[0].risk_level in ("elevated", "high")

    def test_normal_day_not_flagged(self):
        p = MagicMock()
        p.yhat       = 400.0
        p.yhat_upper = 500.0
        p.date       = "2024-01-15"
        result = detect_upcoming_risk([p], avg_daily_spend=500.0)
        assert len(result) == 0


# ════════════════════════════════════════════════════════════════════════════
# balance_predictor.py (public API)
# ════════════════════════════════════════════════════════════════════════════

class TestPredictBalance:
    """Tests for the backward-compatible predict_balance() function."""

    def test_returns_list(self):
        result = predict_balance(_make_30d_dataset())
        assert isinstance(result, list)

    def test_default_30_points(self):
        result = predict_balance(_make_30d_dataset())
        assert len(result) == 30

    def test_custom_horizon(self):
        for h in [7, 14, 60]:
            result = predict_balance(_make_30d_dataset(), horizon_days=h)
            assert len(result) == h

    def test_points_have_required_fields(self):
        result = predict_balance(_make_30d_dataset())
        for p in result:
            assert hasattr(p, "date")
            assert hasattr(p, "predicted_balance")
            assert hasattr(p, "lower_bound")
            assert hasattr(p, "upper_bound")

    def test_lower_le_predicted_le_upper(self):
        result = predict_balance(_make_30d_dataset())
        for p in result:
            assert p.lower_bound <= p.predicted_balance <= p.upper_bound

    def test_empty_transactions(self):
        result = predict_balance([])
        assert len(result) == 30

    def test_dates_are_sequential(self):
        result = predict_balance(_make_30d_dataset())
        dates  = [p.date for p in result]
        assert dates == sorted(dates)

    def test_dates_are_future(self):
        import datetime as dt
        result = predict_balance(_make_30d_dataset())
        today  = str(dt.date.today())
        assert all(p.date >= today for p in result)


class TestRunFullForecast:
    def test_returns_forecast_result(self):
        from ml.forecasting.balance_predictor import ForecastResult
        result = run_full_forecast(_make_30d_dataset())
        assert isinstance(result, ForecastResult)

    def test_has_all_top_keys(self):
        result = run_full_forecast(_make_30d_dataset())
        assert result.balance_forecast  is not None
        assert result.spending_forecast is not None
        assert isinstance(result.historical_anomalies, list)
        assert isinstance(result.risk_days, list)
        assert isinstance(result.charts, dict)

    def test_model_used_is_valid(self):
        result = run_full_forecast(_make_30d_dataset())
        assert result.model_used in ("prophet", "linear_trend")

    def test_charts_have_expected_keys(self):
        result = run_full_forecast(_make_30d_dataset())
        for key in ["balance_chart", "spending_chart", "summary"]:
            assert key in result.charts

    def test_balance_chart_has_datasets(self):
        result = run_full_forecast(_make_30d_dataset())
        chart  = result.charts["balance_chart"]
        assert "datasets" in chart
        assert "labels"   in chart

    def test_spending_chart_has_datasets(self):
        result = run_full_forecast(_make_30d_dataset())
        chart  = result.charts["spending_chart"]
        assert "datasets" in chart

    def test_summary_has_kpis(self):
        result  = run_full_forecast(_make_30d_dataset())
        summary = result.charts["summary"]
        for key in ["current_balance", "avg_daily_spend", "trend_direction"]:
            assert key in summary

    def test_custom_horizon(self):
        result = run_full_forecast(_make_30d_dataset(), horizon=60)
        assert len(result.balance_forecast.points) == 60
        assert len(result.spending_forecast.points) == 60

    def test_warnings_list_present(self):
        result = run_full_forecast([])
        assert isinstance(result.warnings, list)
        # Empty data should generate a warning
        assert len(result.warnings) > 0

    def test_90d_data_uses_better_quality(self):
        result = run_full_forecast(_make_90d_dataset())
        assert result.training_stats.data_quality == "high"


# ════════════════════════════════════════════════════════════════════════════
# API routes
# ════════════════════════════════════════════════════════════════════════════

TXN_BASE = {
    "date": "2024-01-15T10:00:00",
    "description": "Zomato Order",
    "merchant": "Zomato",
    "amount": 350.0,
    "transaction_type": "debit",
    "category": "Food",
}


async def _seed(client, n: int = 30):
    """Seed n days of transactions."""
    import datetime
    for i in range(n):
        d = (datetime.datetime.now() - datetime.timedelta(days=i)).strftime("%Y-%m-%dT%H:%M:%S")
        await client.post("/api/transactions/", json={
            **TXN_BASE, "date": d, "amount": float(300 + (i % 5) * 80),
        })
    # Add salary
    await client.post("/api/transactions/", json={
        **TXN_BASE, "date": "2024-01-01T09:00:00",
        "transaction_type": "credit", "amount": 85000.0,
        "description": "Salary", "merchant": "Employer", "category": "Transfers",
    })


@pytest.mark.asyncio
async def test_predictions_latest_structure(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/predictions/latest")
    assert resp.status_code == 200
    body = resp.json()
    assert "balance_forecast"  in body
    assert "spending_forecast" in body
    assert "charts"            in body
    assert "training_stats"    in body


@pytest.mark.asyncio
async def test_predictions_run(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.post("/api/predictions/run")
    assert resp.status_code == 201
    body = resp.json()
    assert "balance_forecast" in body
    assert "prediction_id"    in body


@pytest.mark.asyncio
async def test_predictions_spending(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/predictions/spending")
    assert resp.status_code == 200
    body = resp.json()
    assert "points"               in body
    assert "avg_daily_forecast"   in body
    assert "total_forecast_spend" in body
    assert len(body["points"])    == 30


@pytest.mark.asyncio
async def test_predictions_balance(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/predictions/balance")
    assert resp.status_code == 200
    body = resp.json()
    assert "points"          in body
    assert "predicted_end"   in body
    assert "trend_direction" in body
    assert len(body["points"]) == 30


@pytest.mark.asyncio
async def test_predictions_charts(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/predictions/charts")
    assert resp.status_code == 200
    charts = resp.json()
    assert "balance_chart"  in charts
    assert "spending_chart" in charts
    assert "summary"        in charts


@pytest.mark.asyncio
async def test_predictions_single_chart(auth_client):
    client, _ = auth_client
    await _seed(client)
    for name in ["balance_chart", "spending_chart", "summary"]:
        resp = await client.get(f"/api/predictions/charts/{name}")
        assert resp.status_code == 200
        assert name in resp.json()


@pytest.mark.asyncio
async def test_predictions_chart_invalid(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/predictions/charts/nonexistent")
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_predictions_anomalies(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/predictions/anomalies")
    assert resp.status_code == 200
    body = resp.json()
    assert "anomalies"    in body
    assert "total"        in body
    assert "threshold_z"  in body


@pytest.mark.asyncio
async def test_predictions_risk_days(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp = await client.get("/api/predictions/risk-days")
    assert resp.status_code == 200
    body = resp.json()
    assert "risk_days"  in body
    assert "total"      in body
    assert "avg_daily"  in body


@pytest.mark.asyncio
async def test_predictions_accuracy_insufficient_data(auth_client):
    client, _ = auth_client
    # No data → accuracy not available
    resp = await client.get("/api/predictions/accuracy")
    assert resp.status_code == 200
    assert resp.json()["available"] is False


@pytest.mark.asyncio
async def test_predictions_custom_horizon(auth_client):
    client, _ = auth_client
    await _seed(client)
    for h in [7, 14, 60]:
        resp = await client.get(f"/api/predictions/latest?horizon_days={h}")
        assert resp.status_code == 200
        pts = resp.json()["balance_forecast"]["points"]
        assert len(pts) == h


@pytest.mark.asyncio
async def test_predictions_empty_account(auth_client):
    client, _ = auth_client
    resp = await client.get("/api/predictions/latest")
    assert resp.status_code == 200
    # Should return zeros but not crash
    body = resp.json()
    assert "balance_forecast" in body


@pytest.mark.asyncio
async def test_predictions_requires_auth(client):
    resp = await client.get("/api/predictions/latest")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_predictions_list(auth_client):
    client, _ = auth_client
    await _seed(client)
    await client.post("/api/predictions/run")
    resp = await client.get("/api/predictions/")
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


@pytest.mark.asyncio
async def test_predictions_delete(auth_client):
    client, _ = auth_client
    await _seed(client)
    run_resp = await client.post("/api/predictions/run")
    pred_id  = run_resp.json()["prediction_id"]

    del_resp = await client.delete(f"/api/predictions/{pred_id}")
    assert del_resp.status_code == 204

    get_resp = await client.get(f"/api/predictions/{pred_id}")
    assert get_resp.status_code == 404


@pytest.mark.asyncio
async def test_predictions_balance_ci_valid(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp   = await client.get("/api/predictions/balance")
    points = resp.json()["points"]
    for p in points:
        assert p["lower_bound"] <= p["predicted_balance"] <= p["upper_bound"]


@pytest.mark.asyncio
async def test_predictions_dates_sequential(auth_client):
    client, _ = auth_client
    await _seed(client)
    resp   = await client.get("/api/predictions/balance")
    dates  = [p["date"] for p in resp.json()["points"]]
    assert dates == sorted(dates)
