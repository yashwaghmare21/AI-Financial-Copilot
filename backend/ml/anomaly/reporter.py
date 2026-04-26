"""
ml/anomaly/reporter.py — Portfolio-level fraud analysis and chart payloads.

Takes a list[FraudResult] and builds:
  - Risk distribution (how many at each level)
  - Top flagged transactions
  - Signal frequency breakdown
  - Risk trend over time (monthly)
  - Chart-ready JSON for the fraud dashboard tab

Exported
────────
  FraudPortfolio     — dataclass
  build_report(results) → FraudPortfolio
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Optional

from ml.anomaly.ensemble import FraudResult


@dataclass
class FraudPortfolio:
    # Counts
    total_scored:      int
    flagged_count:     int
    critical_count:    int
    high_count:        int
    medium_count:      int
    low_count:         int

    # Total financial exposure
    flagged_amount:    float
    critical_amount:   float

    # Top flagged
    top_flagged:       list[dict]   # top 10 by composite_score

    # Signal analysis
    signal_frequency:  dict[str, int]    # signal_name → how many txns triggered it
    top_signals:       list[dict]        # [{signal, count, pct}]

    # Temporal trend
    monthly_risk:      list[dict]        # [{month, flagged, total, rate}]

    # Charts
    charts:            dict

    # Summary text
    risk_summary:      str
    recommendations:   list[str]


def build_report(results: list[FraudResult]) -> FraudPortfolio:
    if not results:
        return FraudPortfolio(
            total_scored=0, flagged_count=0,
            critical_count=0, high_count=0, medium_count=0, low_count=0,
            flagged_amount=0, critical_amount=0,
            top_flagged=[], signal_frequency={}, top_signals=[],
            monthly_risk=[], charts={},
            risk_summary="No transactions to analyse.",
            recommendations=[],
        )

    # Counts by risk level
    flagged   = [r for r in results if r.is_flagged]
    by_level  = Counter(r.risk_level for r in results)

    flagged_amount  = round(sum(r.amount for r in flagged), 2)
    critical_amount = round(sum(r.amount for r in results if r.risk_level == "critical"), 2)

    # Top flagged transactions
    top_flagged = sorted(flagged, key=lambda r: -r.composite_score)[:10]
    top_flagged_out = [
        {
            "transaction_id": r.transaction_id,
            "date":           r.date,
            "amount":         r.amount,
            "merchant":       r.merchant,
            "composite_score":r.composite_score,
            "risk_level":     r.risk_level,
            "primary_reason": r.primary_reason,
            "triggered":      r.triggered_signals,
        }
        for r in top_flagged
    ]

    # Signal frequency
    sig_freq: dict[str, int] = Counter()
    for r in results:
        for sig in r.triggered_signals:
            sig_freq[sig] += 1

    total = len(results)
    top_signals_out = [
        {"signal": sig, "count": count, "pct": round(count / total * 100, 1)}
        for sig, count in sig_freq.most_common(10)
    ]

    # Monthly risk trend
    monthly_data: dict[str, dict] = defaultdict(lambda: {"flagged": 0, "total": 0})
    for r in results:
        if r.date:
            month = r.date[:7]   # "YYYY-MM"
            monthly_data[month]["total"]   += 1
            if r.is_flagged:
                monthly_data[month]["flagged"] += 1

    monthly_risk = [
        {
            "month":   month,
            "flagged": d["flagged"],
            "total":   d["total"],
            "rate":    round(d["flagged"] / d["total"] * 100, 1) if d["total"] else 0.0,
        }
        for month, d in sorted(monthly_data.items())
    ]

    # Recommendations
    recommendations = _build_recommendations(results, sig_freq, flagged)

    # Risk summary
    flag_rate = round(len(flagged) / len(results) * 100, 1)
    if len(flagged) == 0:
        risk_summary = "No suspicious transactions detected. Your account looks healthy."
    elif by_level.get("critical", 0) >= 3:
        risk_summary = (
            f"⚠️ {by_level.get('critical', 0)} critical-risk transactions detected. "
            "Immediate review recommended."
        )
    elif flag_rate > 10:
        risk_summary = (
            f"{len(flagged)} flagged transactions ({flag_rate}% of total). "
            "Elevated fraud risk — review recommended."
        )
    else:
        risk_summary = (
            f"{len(flagged)} low-risk anomalies detected ({flag_rate}% of total). "
            "No immediate action needed."
        )

    charts = _build_charts(results, by_level, sig_freq, monthly_risk)

    return FraudPortfolio(
        total_scored    = len(results),
        flagged_count   = len(flagged),
        critical_count  = by_level.get("critical", 0),
        high_count      = by_level.get("high",     0),
        medium_count    = by_level.get("medium",   0),
        low_count       = by_level.get("low",      0),
        flagged_amount  = flagged_amount,
        critical_amount = critical_amount,
        top_flagged     = top_flagged_out,
        signal_frequency = dict(sig_freq),
        top_signals     = top_signals_out,
        monthly_risk    = monthly_risk,
        charts          = charts,
        risk_summary    = risk_summary,
        recommendations = recommendations,
    )


def _build_recommendations(
    results:   list[FraudResult],
    sig_freq:  dict[str, int],
    flagged:   list[FraudResult],
) -> list[str]:
    tips = []
    if sig_freq.get("duplicate_attempt", 0) >= 1:
        tips.append("Review duplicate transactions — check with your bank for double charges.")
    if sig_freq.get("keyword_match", 0) >= 2:
        tips.append("Multiple transactions contain suspicious keywords. Verify these merchants.")
    if sig_freq.get("velocity_burst", 0) >= 1:
        tips.append("Unusual transaction velocity detected. Consider enabling login alerts.")
    if sig_freq.get("odd_hour", 0) >= 3:
        tips.append("Several late-night transactions detected. Enable 2-factor auth for your card.")
    if sig_freq.get("new_merchant", 0) >= 5:
        tips.append("Many new merchants in your history. Ensure receipts match your records.")
    if not tips:
        tips.append("Continue monitoring your account regularly for any unexpected charges.")
    return tips[:4]


def _build_charts(
    results:      list[FraudResult],
    by_level:     Counter,
    sig_freq:     dict[str, int],
    monthly_risk: list[dict],
) -> dict:
    LEVEL_COLOURS = {
        "none":     "#22c55e",
        "low":      "#eab308",
        "medium":   "#f97316",
        "high":     "#ef4444",
        "critical": "#7f1d1d",
    }

    # ── Risk distribution donut ───────────────────────────────────────────
    levels   = ["critical", "high", "medium", "low", "none"]
    donut = {
        "type":   "pie",
        "labels": [l.title() for l in levels],
        "datasets": [{
            "data":            [by_level.get(l, 0) for l in levels],
            "backgroundColor": [LEVEL_COLOURS[l] for l in levels],
            "borderWidth":     2,
            "borderColor":     "#1e293b",
        }],
        "total": len(results),
    }

    # ── Score histogram ───────────────────────────────────────────────────
    buckets = [0] * 10
    for r in results:
        idx = min(int(r.composite_score * 10), 9)
        buckets[idx] += 1

    histogram = {
        "type":   "bar",
        "labels": [f"{i*10}–{i*10+10}%" for i in range(10)],
        "datasets": [{
            "label":           "Transactions",
            "data":            buckets,
            "backgroundColor": [
                "#ef4444" if i >= 5 else "#eab308" if i >= 2 else "#22c55e"
                for i in range(10)
            ],
            "borderRadius": 4,
        }],
    }

    # ── Signal frequency bar ──────────────────────────────────────────────
    SIGNAL_LABELS = {
        "amount_spike":       "Amount Spike",
        "new_merchant":       "New Merchant",
        "odd_hour":           "Odd Hour",
        "velocity_burst":     "Velocity Burst",
        "round_large_amount": "Round Amount",
        "keyword_match":      "Keyword Match",
        "merchant_mismatch":  "Merchant Mismatch",
        "category_anomaly":   "Category Anomaly",
        "duplicate_attempt":  "Duplicate",
        "foreign_pattern":    "Foreign Pattern",
    }
    sorted_sigs = sorted(sig_freq.items(), key=lambda x: -x[1])[:8]
    signal_bar = {
        "type":        "bar",
        "orientation": "horizontal",
        "labels":      [SIGNAL_LABELS.get(k, k) for k, _ in sorted_sigs],
        "datasets": [{
            "label":           "Times Triggered",
            "data":            [v for _, v in sorted_sigs],
            "backgroundColor": "#ef4444aa",
            "borderRadius":    4,
        }],
    }

    # ── Monthly risk trend ────────────────────────────────────────────────
    monthly_trend = {
        "type":   "line",
        "labels": [m["month"] for m in monthly_risk],
        "datasets": [
            {
                "label":           "Flagged Transactions",
                "data":            [m["flagged"] for m in monthly_risk],
                "borderColor":     "#ef4444",
                "fill":            False,
                "tension":         0.3,
            },
            {
                "label":           "Flag Rate %",
                "data":            [m["rate"] for m in monthly_risk],
                "borderColor":     "#f97316",
                "fill":            False,
                "tension":         0.3,
                "yAxisID":         "y2",
            },
        ],
    }

    return {
        "risk_donut":    donut,
        "score_histogram": histogram,
        "signal_bar":    signal_bar,
        "monthly_trend": monthly_trend,
    }
