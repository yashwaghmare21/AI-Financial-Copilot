"""
services/ai_assistant.py  —  LLM-powered financial Q&A assistant.

Architecture
────────────
  FinancialAssistant
    ├── _classify_intent(message) → Intent
    ├── _fetch_context(intent, transactions, user) → ContextBundle
    ├── _call_tool(name, args, bundle) → str            ← Claude tool-use loop
    └── respond(...) → (reply, sources, tool_calls)

Tool registry (7 tools Claude can call)
────────────────────────────────────────
  get_spending_summary        Total spend / income / net balance / category breakdown
  get_category_detail         Deep-dive on one spending category
  get_monthly_trends          Month-over-month spending and income
  get_top_merchants           Highest-spend merchants
  get_financial_health_score  8-dimension health score
  get_subscriptions           Detected recurring payments and monthly cost
  get_recent_transactions     Last N transactions (filterable)
  get_fraud_summary           Fraud-flagged transactions summary

Design decisions
────────────────
  • Intent pre-classification limits which tools are offered per turn → 
    fewer tokens, faster responses, less hallucination.
  • Tool results are injected as a "tool" role message, not crammed into
    the system prompt, so Claude can reason about them naturally.
  • The context bundle is computed once per request; individual tools
    return pre-computed slices from it — no repeated DB hits.
  • Streaming is supported via respond_streaming() for SSE endpoints.
  • Full graceful fallback when the Anthropic API is unavailable.
"""
from __future__ import annotations

import json
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import auto, Enum
from typing import AsyncIterator, Optional

from models.transaction import Transaction, TransactionType, Category
from models.schemas import ChatMessage
from models.user import User
from services.analytics import compute_analytics
from services.health_score import compute_health_score
from services.subscription_detector import detect_subscriptions
from ml.anomaly.fraud_detector import get_flagged
from core.config import settings


# ─────────────────────────────────────────────────────────────────────────────
# Intent classification
# ─────────────────────────────────────────────────────────────────────────────

class Intent(Enum):
    SPENDING        = auto()   # spending totals, categories, budgets
    TRANSACTIONS    = auto()   # listing / searching transactions
    SUBSCRIPTIONS   = auto()   # recurring payments
    HEALTH          = auto()   # health score, savings rate
    FRAUD           = auto()   # suspicious transactions
    FORECAST        = auto()   # future predictions (no live tool, uses context)
    GENERAL         = auto()   # catch-all / multi-topic

_INTENT_KEYWORDS: list[tuple[Intent, list[str]]] = [
    (Intent.SPENDING,     ["spend", "spent", "spending", "category", "categories",
                           "food", "shopping", "travel", "bills", "entertainment",
                           "merchant", "vendor", "how much", "budget", "total"]),
    (Intent.TRANSACTIONS, ["transaction", "txn", "payment", "charge", "purchase",
                           "recent", "last", "history", "list", "show me"]),
    (Intent.SUBSCRIPTIONS,["subscription", "subscriptions", "recurring", "netflix",
                           "amazon prime", "spotify", "monthly charge", "annual"]),
    (Intent.HEALTH,       ["health", "score", "grade", "savings", "save", "saving",
                           "ratio", "emergency", "improve", "financial fitness"]),
    (Intent.FRAUD,        ["fraud", "suspicious", "flagged", "unusual", "risk",
                           "alert", "unauthorised", "unauthorized", "strange"]),
    (Intent.FORECAST,     ["forecast", "predict", "future", "next month", "projection",
                           "will i", "expected", "trend"]),
]

def classify_intent(message: str) -> Intent:
    lowered = message.lower()
    scores: dict[Intent, int] = defaultdict(int)
    for intent, keywords in _INTENT_KEYWORDS:
        for kw in keywords:
            if kw in lowered:
                scores[intent] += 1
    if not scores:
        return Intent.GENERAL
    top = max(scores, key=lambda k: scores[k])
    return top if scores[top] > 0 else Intent.GENERAL


# ─────────────────────────────────────────────────────────────────────────────
# Context bundle  (computed once per request)
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class ContextBundle:
    """Pre-computed analytics data for the current user+request."""
    user:              User
    transactions:      list[Transaction]
    intent:            Intent

    # Lazy-computed fields (populated in _build_context)
    analytics:         Optional[object]        = None
    health:            Optional[object]        = None
    subscriptions:     list[dict]              = field(default_factory=list)
    fraud_flagged:     list[dict]              = field(default_factory=list)
    sources_used:      list[str]               = field(default_factory=list)

    @property
    def debits(self) -> list[Transaction]:
        return [t for t in self.transactions if t.transaction_type == TransactionType.DEBIT]

    @property
    def credits(self) -> list[Transaction]:
        return [t for t in self.transactions if t.transaction_type == TransactionType.CREDIT]

    def fmt(self, amount: float) -> str:
        if abs(amount) >= 100_000:
            return f"₹{amount / 100_000:.1f}L"
        if abs(amount) >= 1_000:
            return f"₹{amount:,.0f}"
        return f"₹{amount:.0f}"


# ─────────────────────────────────────────────────────────────────────────────
# Tool definitions  (sent to Claude in tools=[...])
# ─────────────────────────────────────────────────────────────────────────────

ALL_TOOLS = [
    {
        "name": "get_spending_summary",
        "description": (
            "Returns total spending, income, net balance, and category breakdown "
            "for all available transactions. Use this for general 'how much did I spend' "
            "questions or when you need the overall picture."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "include_monthly": {
                    "type": "boolean",
                    "description": "Include month-by-month breakdown",
                    "default": False,
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_category_detail",
        "description": (
            "Deep-dives into a single spending category. Returns total, count, "
            "top merchants in that category, and trend vs prior period."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "category": {
                    "type": "string",
                    "enum": [c.value for c in Category],
                    "description": "The spending category to analyse.",
                },
            },
            "required": ["category"],
        },
    },
    {
        "name": "get_monthly_trends",
        "description": (
            "Returns month-over-month spending and income trends. "
            "Use when asked about trends, changes over time, or 'last month vs this month'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "last_n_months": {
                    "type": "integer",
                    "description": "Number of recent months to include (default: 6)",
                    "default": 6,
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_top_merchants",
        "description": (
            "Returns the top merchants by total spending. "
            "Use for 'where do I spend most' or merchant-specific questions."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "top_n": {
                    "type": "integer",
                    "description": "Number of merchants to return (default: 10)",
                    "default": 10,
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_financial_health_score",
        "description": (
            "Returns the financial health score (0-100), grade, and dimension breakdown. "
            "Use for health, savings rate, emergency fund, or 'how am I doing' questions."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "get_subscriptions",
        "description": (
            "Returns all detected recurring subscriptions and monthly cost summary. "
            "Use for subscription, recurring payment, or 'what am I paying monthly' questions."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "include_churned": {
                    "type": "boolean",
                    "description": "Include subscriptions that appear cancelled",
                    "default": False,
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_recent_transactions",
        "description": (
            "Returns the most recent transactions, optionally filtered by category or merchant. "
            "Use when asked to 'show me', 'list', or find specific transactions."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "Number of transactions to return (max 20, default 10)",
                    "default": 10,
                },
                "category": {
                    "type": "string",
                    "enum": [c.value for c in Category] + [""],
                    "description": "Filter to a specific category (optional)",
                    "default": "",
                },
                "merchant": {
                    "type": "string",
                    "description": "Filter by merchant name substring (optional)",
                    "default": "",
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_fraud_summary",
        "description": (
            "Returns a summary of transactions flagged as potentially suspicious or fraudulent. "
            "Use for fraud, unusual activity, or security questions."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
]

# Map intent → tools to offer (reduces noise for focused questions)
INTENT_TOOL_MAP: dict[Intent, list[str]] = {
    Intent.SPENDING:       ["get_spending_summary", "get_category_detail",
                            "get_top_merchants", "get_monthly_trends"],
    Intent.TRANSACTIONS:   ["get_recent_transactions", "get_spending_summary"],
    Intent.SUBSCRIPTIONS:  ["get_subscriptions", "get_spending_summary"],
    Intent.HEALTH:         ["get_financial_health_score", "get_spending_summary",
                            "get_subscriptions"],
    Intent.FRAUD:          ["get_fraud_summary", "get_recent_transactions"],
    Intent.FORECAST:       ["get_spending_summary", "get_monthly_trends",
                            "get_financial_health_score"],
    Intent.GENERAL:        [t["name"] for t in ALL_TOOLS],   # all tools
}


# ─────────────────────────────────────────────────────────────────────────────
# Tool execution  (pure functions, no I/O)
# ─────────────────────────────────────────────────────────────────────────────

def _exec_get_spending_summary(args: dict, bundle: ContextBundle) -> dict:
    a = bundle.analytics
    if a is None:
        return {"error": "No analytics data available. Upload transactions first."}

    result: dict = {
        "total_spent":   a.total_spent,
        "total_income":  a.total_income,
        "net_balance":   a.net_balance,
        "top_category":  a.top_category,
        "transaction_count": a.transaction_count,
        "avg_transaction":   a.avg_transaction_amount,
        "monthly_income":    bundle.user.monthly_income,
        "savings_rate_pct": round(
            max(0, (a.net_balance / max(a.total_income, 1)) * 100), 1
        ),
        "categories": [
            {
                "category":   c.category,
                "total":      c.total,
                "count":      c.count,
                "pct_of_spend": c.percentage,
                "pct_of_income": round(c.total / max(bundle.user.monthly_income, 1) * 100, 1),
            }
            for c in a.category_breakdown[:8]
        ],
    }

    if args.get("include_monthly") and a.monthly_trends:
        result["monthly"] = [
            {"month": m.month, "spent": m.total_spent,
             "income": m.total_income, "net": m.net}
            for m in a.monthly_trends[-6:]
        ]

    return result


def _exec_get_category_detail(args: dict, bundle: ContextBundle) -> dict:
    cat_name = args.get("category", "")
    a = bundle.analytics
    if a is None:
        return {"error": "No analytics data available."}

    cat_data = next(
        (c for c in a.category_breakdown if c.category == cat_name), None
    )
    if cat_data is None:
        return {"error": f"No transactions found in category '{cat_name}'."}

    # Top merchants in this category
    merch_totals: dict[str, float] = defaultdict(float)
    merch_counts: dict[str, int]   = defaultdict(int)
    for t in bundle.debits:
        if t.category.value == cat_name and t.merchant:
            merch_totals[t.merchant] += t.amount
            merch_counts[t.merchant] += 1

    top_merch = sorted(merch_totals.items(), key=lambda x: -x[1])[:5]

    # Monthly trend in this category
    monthly: dict[str, float] = defaultdict(float)
    for t in bundle.debits:
        if t.category.value == cat_name:
            monthly[t.date.strftime("%Y-%m")] += t.amount
    monthly_list = [{"month": m, "total": round(v, 2)}
                    for m, v in sorted(monthly.items())[-6:]]

    # Avg per transaction
    amounts = [t.amount for t in bundle.debits if t.category.value == cat_name]
    avg = statistics.mean(amounts) if amounts else 0

    return {
        "category":         cat_name,
        "total_spent":      cat_data.total,
        "transaction_count":cat_data.count,
        "pct_of_all_spending": cat_data.percentage,
        "pct_of_income":    round(cat_data.total / max(bundle.user.monthly_income, 1) * 100, 1),
        "avg_per_txn":      round(avg, 2),
        "top_merchants":    [{"merchant": m, "total": round(v, 2), "count": merch_counts[m]}
                             for m, v in top_merch],
        "monthly_trend":    monthly_list,
    }


def _exec_get_monthly_trends(args: dict, bundle: ContextBundle) -> dict:
    a = bundle.analytics
    if a is None or not a.monthly_trends:
        return {"error": "No monthly data available."}

    n = min(args.get("last_n_months", 6), len(a.monthly_trends))
    months = a.monthly_trends[-n:]

    if len(months) >= 2:
        first_spend = months[0].total_spent
        last_spend  = months[-1].total_spent
        trend_pct   = round((last_spend - first_spend) / max(first_spend, 1) * 100, 1)
        mom_change  = round(months[-1].total_spent - months[-2].total_spent, 2)
        mom_pct     = round(mom_change / max(months[-2].total_spent, 1) * 100, 1)
    else:
        trend_pct = mom_change = mom_pct = 0

    return {
        "months": [
            {"month": m.month, "total_spent": m.total_spent,
             "total_income": m.total_income, "net": m.net}
            for m in months
        ],
        "trend_over_period_pct": trend_pct,
        "mom_change":            mom_change,
        "mom_change_pct":        mom_pct,
        "avg_monthly_spend":     round(
            statistics.mean(m.total_spent for m in months), 2
        ),
        "best_month": min(months, key=lambda m: m.total_spent).month if months else None,
        "worst_month":max(months, key=lambda m: m.total_spent).month if months else None,
    }


def _exec_get_top_merchants(args: dict, bundle: ContextBundle) -> dict:
    a = bundle.analytics
    if a is None or not a.top_merchants:
        return {"error": "No merchant data available."}

    n = min(args.get("top_n", 10), len(a.top_merchants))
    total_spend = a.total_spent or 1

    return {
        "merchants": [
            {
                "merchant":    m.merchant,
                "total":       m.total,
                "count":       m.transaction_count,
                "avg_txn":     round(m.total / max(m.transaction_count, 1), 2),
                "pct_of_spend":round(m.total / total_spend * 100, 1),
            }
            for m in a.top_merchants[:n]
        ],
        "top_merchant":       a.top_merchants[0].merchant if a.top_merchants else None,
        "top_3_account_for":  round(
            sum(m.total for m in a.top_merchants[:3]) / total_spend * 100, 1
        ) if len(a.top_merchants) >= 3 else None,
    }


def _exec_get_financial_health_score(args: dict, bundle: ContextBundle) -> dict:
    h = bundle.health
    if h is None:
        return {"error": "Health score not available."}

    return {
        "score":              h.score,
        "grade":              h.grade,
        "status":             _grade_label(h.grade),
        "savings_rate_pct":   round(h.savings_ratio * 100, 1),
        "subscription_burden_pct": round(h.subscription_burden * 100, 1),
        "spending_volatility":round(h.spending_volatility, 3),
        "suggestions":        h.suggestions[:4],
        "breakdown": {
            "savings":       h.breakdown.savings if hasattr(h.breakdown, "savings") else None,
            "subscriptions": h.breakdown.subscriptions if hasattr(h.breakdown, "subscriptions") else None,
            "bills":         h.breakdown.bills if hasattr(h.breakdown, "bills") else None,
        },
        "context": {
            "monthly_income":     bundle.user.monthly_income,
            "avg_monthly_spend":  round(
                bundle.analytics.total_spent / max(len(set(
                    t.date.strftime("%Y-%m") for t in bundle.transactions
                )), 1), 2
            ) if bundle.analytics else 0,
        },
    }


def _grade_label(grade: str) -> str:
    return {"A": "Excellent", "B": "Good", "C": "Fair", "D": "Needs work", "F": "Critical"}.get(grade, grade)


def _exec_get_subscriptions(args: dict, bundle: ContextBundle) -> dict:
    subs = bundle.subscriptions
    include_churned = args.get("include_churned", False)

    if not include_churned:
        active = [s for s in subs if not s.get("churned", False)]
    else:
        active = subs

    total_monthly = sum(s.get("monthly_cost", 0) for s in active)
    total_annual  = total_monthly * 12
    income_pct    = round(total_monthly / max(bundle.user.monthly_income, 1) * 100, 1)

    return {
        "total_active": len(active),
        "total_monthly_cost": round(total_monthly, 2),
        "total_annual_cost":  round(total_annual, 2),
        "pct_of_income":      income_pct,
        "burden_level":       "high" if income_pct > 15 else "moderate" if income_pct > 8 else "low",
        "subscriptions": [
            {
                "merchant":    s.get("merchant", "Unknown"),
                "monthly_cost":s.get("monthly_cost", 0),
                "frequency":   s.get("frequency", "monthly"),
                "churned":     s.get("churned", False),
            }
            for s in sorted(active, key=lambda x: -x.get("monthly_cost", 0))[:10]
        ],
    }


def _exec_get_recent_transactions(args: dict, bundle: ContextBundle) -> dict:
    limit   = min(args.get("limit", 10), 20)
    cat_filter  = args.get("category", "")
    merch_filter = (args.get("merchant", "") or "").lower()

    txns = sorted(bundle.transactions, key=lambda t: t.date, reverse=True)

    if cat_filter:
        txns = [t for t in txns if t.category.value == cat_filter]
    if merch_filter:
        txns = [t for t in txns if merch_filter in (t.merchant or "").lower()]

    sliced = txns[:limit]
    return {
        "transactions": [
            {
                "date":     str(t.date.date()) if hasattr(t.date, "date") else str(t.date),
                "merchant": t.merchant or "—",
                "amount":   t.amount,
                "type":     t.transaction_type.value,
                "category": t.category.value,
                "flagged":  t.is_flagged,
            }
            for t in sliced
        ],
        "count":         len(sliced),
        "filters_applied": {
            "category": cat_filter or None,
            "merchant": merch_filter or None,
        },
    }


def _exec_get_fraud_summary(args: dict, bundle: ContextBundle) -> dict:
    flagged = bundle.fraud_flagged
    total_flagged_amount = sum(t.get("amount", 0) for t in flagged)

    risk_levels: dict[str, int] = defaultdict(int)
    for t in flagged:
        risk_levels[t.get("risk_level", "unknown")] += 1

    return {
        "total_flagged":        len(flagged),
        "total_flagged_amount": round(total_flagged_amount, 2),
        "risk_level_counts":    dict(risk_levels),
        "flagged_transactions": [
            {
                "date":     t.get("date", "—"),
                "merchant": t.get("merchant", "—"),
                "amount":   t.get("amount", 0),
                "risk_level": t.get("risk_level", "unknown"),
                "reasons":  t.get("triggered", [])[:3],
            }
            for t in sorted(flagged, key=lambda x: -x.get("fraud_score", 0))[:5]
        ],
        "status": "clean" if len(flagged) == 0 else "review recommended",
    }


# Dispatch table
_TOOL_DISPATCH = {
    "get_spending_summary":        _exec_get_spending_summary,
    "get_category_detail":         _exec_get_category_detail,
    "get_monthly_trends":          _exec_get_monthly_trends,
    "get_top_merchants":           _exec_get_top_merchants,
    "get_financial_health_score":  _exec_get_financial_health_score,
    "get_subscriptions":           _exec_get_subscriptions,
    "get_recent_transactions":     _exec_get_recent_transactions,
    "get_fraud_summary":           _exec_get_fraud_summary,
}


# ─────────────────────────────────────────────────────────────────────────────
# System prompt
# ─────────────────────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are an expert AI financial advisor embedded in a personal finance app called FinCopilot.

You have access to tools that query the user's real transaction data. Always call the appropriate tool(s) before answering financial questions — never guess or make up numbers.

Guidelines:
- Use ₹ (Indian Rupee) for all currency values.
- Be specific: cite actual figures from the tool results.
- Keep responses concise (under 180 words) unless the user asks for a detailed breakdown.
- Highlight actionable insights: if something is high, say what to do about it.
- When referencing percentages, explain what they mean in context.
- Format numbers readably: use ₹1.2L for lakhs, ₹45K for thousands.
- Never fabricate transaction data. If a tool returns no data, say so honestly.
- Maintain a warm, professional tone — like a knowledgeable friend, not a formal report.

You can use markdown (bold, bullet lists) for structure, but keep it light.
"""


# ─────────────────────────────────────────────────────────────────────────────
# Main assistant class
# ─────────────────────────────────────────────────────────────────────────────

class FinancialAssistant:
    """
    LLM-powered financial Q&A assistant with tool-use and analytics context.

    Usage
    ─────
    assistant = FinancialAssistant()
    reply, sources, tool_calls = await assistant.respond(
        user_message="How much did I spend on food?",
        history=[...],
        transactions=[...],
        user=current_user,
    )

    # Streaming (for SSE endpoints)
    async for chunk in assistant.respond_streaming(...):
        yield f"data: {chunk}\n\n"
    """

    MAX_TOOL_ROUNDS = 4          # safety cap on tool-use iterations
    HISTORY_WINDOW  = 10         # last N conversation turns

    # ── Context preparation ──────────────────────────────────────────────────

    def _build_bundle(
        self,
        transactions: list[Transaction],
        user: User,
        intent: Intent,
    ) -> ContextBundle:
        bundle = ContextBundle(
            user=user,
            transactions=transactions,
            intent=intent,
        )

        if not transactions:
            return bundle

        # Always compute analytics — it's the cheapest and most commonly needed
        bundle.analytics  = compute_analytics(transactions)
        bundle.sources_used.append("analytics")

        # Compute health only when relevant
        if intent in (Intent.HEALTH, Intent.GENERAL, Intent.SPENDING):
            bundle.health = compute_health_score(transactions, user.monthly_income)
            bundle.sources_used.append("health_score")

        # Subscriptions
        if intent in (Intent.SUBSCRIPTIONS, Intent.GENERAL, Intent.HEALTH):
            try:
                raw_subs = detect_subscriptions(transactions)
                bundle.subscriptions = raw_subs if isinstance(raw_subs, list) else []
                bundle.sources_used.append("subscriptions")
            except Exception:
                bundle.subscriptions = []

        # Fraud (only when asked — more expensive)
        if intent in (Intent.FRAUD, Intent.GENERAL):
            try:
                flagged = get_flagged(transactions)
                # Enrich with transaction metadata
                txn_map = {t.id: t for t in transactions if t.id}
                enriched = []
                for f in flagged:
                    tid = f.get("transaction_id")
                    txn = txn_map.get(tid)
                    enriched.append({
                        **f,
                        "date":     str(txn.date.date()) if txn and hasattr(txn.date, "date") else "—",
                        "merchant": txn.merchant if txn else "—",
                        "amount":   txn.amount if txn else 0,
                    })
                bundle.fraud_flagged = enriched
                bundle.sources_used.append("fraud_detection")
            except Exception:
                bundle.fraud_flagged = []

        return bundle

    # ── Tool execution ───────────────────────────────────────────────────────

    def _execute_tool(
        self, tool_name: str, tool_input: dict, bundle: ContextBundle
    ) -> str:
        handler = _TOOL_DISPATCH.get(tool_name)
        if handler is None:
            return json.dumps({"error": f"Unknown tool: {tool_name}"})
        try:
            result = handler(tool_input, bundle)
            return json.dumps(result, default=str)
        except Exception as exc:
            return json.dumps({"error": f"Tool error: {exc}"})

    # ── Offline fallback ─────────────────────────────────────────────────────

    def _offline_response(
        self,
        message: str,
        bundle: ContextBundle,
    ) -> tuple[str, list[str], list[str]]:
        """
        Rule-based response when the Anthropic API is unreachable.
        Returns (reply, sources, tool_calls_performed).
        """
        msg = message.lower()
        a   = bundle.analytics
        u   = bundle.user

        if a is None:
            return (
                "No transaction data found. Upload a bank statement to get started.",
                [],
                [],
            )

        # Subscription question
        if "subscription" in msg:
            subs = bundle.subscriptions
            total = sum(s.get("monthly_cost", 0) for s in subs)
            names = ", ".join(s.get("merchant", "?") for s in subs[:4])
            return (
                f"I detected **{len(subs)} subscriptions** totalling "
                f"**₹{total:,.0f}/month**. "
                f"{'Top services: ' + names + '.' if names else ''} "
                f"This is {round(total / max(u.monthly_income, 1) * 100, 1)}% of your income.",
                bundle.sources_used,
                ["get_subscriptions"],
            )

        # Category question
        for cat in Category:
            if cat.value.lower() in msg:
                match = next(
                    (c for c in a.category_breakdown if c.category == cat.value), None
                )
                if match:
                    return (
                        f"You spent **₹{match.total:,.0f}** on {cat.value} "
                        f"({match.percentage:.1f}% of total spending, {match.count} transactions).",
                        bundle.sources_used,
                        ["get_category_detail"],
                    )

        # Health question
        if bundle.health and any(w in msg for w in ("health", "score", "grade", "saving")):
            h = bundle.health
            return (
                f"Your financial health score is **{h.score}/100 (Grade {h.grade})**. "
                f"Savings rate: {h.savings_ratio * 100:.1f}%. "
                f"{'Top tip: ' + h.suggestions[0] if h.suggestions else ''}",
                bundle.sources_used,
                ["get_financial_health_score"],
            )

        # Fraud
        if any(w in msg for w in ("fraud", "suspicious", "flagged")):
            n = len(bundle.fraud_flagged)
            return (
                f"{'No suspicious transactions detected.' if n == 0 else f'{n} transaction(s) flagged as potentially suspicious. Review them in the Fraud tab.'}",
                bundle.sources_used,
                ["get_fraud_summary"],
            )

        # Default: spending summary
        return (
            f"**Spending summary:** You spent ₹{a.total_spent:,.0f} total "
            f"(income ₹{a.total_income:,.0f}, net ₹{a.net_balance:,.0f}). "
            f"Top category: **{a.top_category}**. "
            f"Ask me about any category, subscriptions, health score, or recent transactions.",
            bundle.sources_used,
            ["get_spending_summary"],
        )

    # ── Main respond  ────────────────────────────────────────────────────────

    async def respond(
        self,
        user_message:  str,
        history:       list[ChatMessage],
        transactions:  list[Transaction],
        user:          User,
    ) -> tuple[str, list[str], list[str]]:
        """
        Respond to a user message using Claude with tool use.

        Returns
        ───────
        (reply_text, sources_queried, tool_names_called)
        """
        intent = classify_intent(user_message)
        bundle = self._build_bundle(transactions, user, intent)

        # Select tools appropriate for this intent
        tool_names  = INTENT_TOOL_MAP.get(intent, [t["name"] for t in ALL_TOOLS])
        tools       = [t for t in ALL_TOOLS if t["name"] in tool_names]

        # Build conversation history
        messages: list[dict] = [
            {"role": m.role, "content": m.content}
            for m in history[-(self.HISTORY_WINDOW):]
        ]
        messages.append({"role": "user", "content": user_message})

        tools_called: list[str] = []

        try:
            import anthropic
            client  = anthropic.Anthropic(api_key=settings.anthropic_api_key)

            # Agentic tool-use loop
            for _round in range(self.MAX_TOOL_ROUNDS):
                response = client.messages.create(
                    model       = settings.llm_model,
                    max_tokens  = settings.llm_max_tokens,
                    system      = SYSTEM_PROMPT,
                    tools       = tools,
                    messages    = messages,
                )

                # Check stop reason
                if response.stop_reason == "end_turn":
                    # Final text response
                    text = next(
                        (b.text for b in response.content if hasattr(b, "text")), ""
                    )
                    return text, bundle.sources_used, tools_called

                if response.stop_reason == "tool_use":
                    # Execute every requested tool call
                    tool_use_blocks = [
                        b for b in response.content
                        if hasattr(b, "type") and b.type == "tool_use"
                    ]
                    if not tool_use_blocks:
                        break

                    # Append Claude's assistant message (with tool_use blocks)
                    messages.append({
                        "role": "assistant",
                        "content": [
                            {
                                "type":  block.type,
                                "id":    block.id,
                                "name":  block.name,
                                "input": block.input,
                            }
                            if hasattr(block, "name")
                            else {"type": "text", "text": block.text}
                            for block in response.content
                        ],
                    })

                    # Build a single user message with all tool results
                    tool_results = []
                    for block in tool_use_blocks:
                        tools_called.append(block.name)
                        result_json = self._execute_tool(block.name, block.input, bundle)
                        tool_results.append({
                            "type":       "tool_result",
                            "tool_use_id": block.id,
                            "content":    result_json,
                        })

                    messages.append({"role": "user", "content": tool_results})
                    continue

                # Unexpected stop reason — fall through to offline
                break

            # Reached max rounds without end_turn — extract any text found
            for msg in reversed(messages):
                if msg["role"] == "assistant":
                    content = msg.get("content", "")
                    if isinstance(content, list):
                        text = next(
                            (b.get("text", "") for b in content
                             if isinstance(b, dict) and b.get("type") == "text"), ""
                        )
                    else:
                        text = str(content)
                    if text:
                        return text, bundle.sources_used, tools_called

        except Exception:
            pass   # fall through to offline response

        return self._offline_response(user_message, bundle)

    # ── Streaming respond ────────────────────────────────────────────────────

    async def respond_streaming(
        self,
        user_message:  str,
        history:       list[ChatMessage],
        transactions:  list[Transaction],
        user:          User,
    ) -> AsyncIterator[str]:
        """
        Streaming version. Yields JSON-serialised SSE events:
          {"type": "text",    "delta": "..."}
          {"type": "tool",    "name": "...", "status": "calling|done"}
          {"type": "sources", "sources": [...], "tools": [...]}
          {"type": "done"}
          {"type": "error",   "message": "..."}
        """
        intent      = classify_intent(user_message)
        bundle      = self._build_bundle(transactions, user, intent)
        tool_names  = INTENT_TOOL_MAP.get(intent, [t["name"] for t in ALL_TOOLS])
        tools       = [t for t in ALL_TOOLS if t["name"] in tool_names]

        messages: list[dict] = [
            {"role": m.role, "content": m.content}
            for m in history[-(self.HISTORY_WINDOW):]
        ]
        messages.append({"role": "user", "content": user_message})

        tools_called: list[str] = []

        try:
            import anthropic

            client = anthropic.Anthropic(api_key=settings.anthropic_api_key)

            for _round in range(self.MAX_TOOL_ROUNDS):
                with client.messages.stream(
                    model      = settings.llm_model,
                    max_tokens = settings.llm_max_tokens,
                    system     = SYSTEM_PROMPT,
                    tools      = tools,
                    messages   = messages,
                ) as stream:
                    accumulated_text  = ""
                    tool_use_blocks: list[dict] = []
                    current_tool: dict | None   = None
                    stop_reason = "end_turn"

                    for event in stream:
                        etype = getattr(event, "type", "")

                        if etype == "content_block_start":
                            blk = event.content_block
                            if getattr(blk, "type", "") == "tool_use":
                                current_tool = {
                                    "id":    blk.id,
                                    "name":  blk.name,
                                    "input": "",
                                }
                                yield json.dumps({
                                    "type":   "tool",
                                    "name":   blk.name,
                                    "status": "calling",
                                }) + "\n"

                        elif etype == "content_block_delta":
                            delta = event.delta
                            dtype = getattr(delta, "type", "")

                            if dtype == "text_delta":
                                chunk = delta.text
                                accumulated_text += chunk
                                yield json.dumps({"type": "text", "delta": chunk}) + "\n"

                            elif dtype == "input_json_delta" and current_tool:
                                current_tool["input"] += delta.partial_json

                        elif etype == "content_block_stop" and current_tool:
                            try:
                                current_tool["input"] = json.loads(current_tool["input"])
                            except (json.JSONDecodeError, TypeError):
                                current_tool["input"] = {}
                            tool_use_blocks.append(current_tool)
                            current_tool = None

                        elif etype == "message_delta":
                            stop_reason = getattr(event.delta, "stop_reason", "end_turn")

                    if stop_reason == "end_turn":
                        break   # Final answer already streamed

                    if stop_reason == "tool_use" and tool_use_blocks:
                        # Build assistant message
                        assistant_content = []
                        if accumulated_text:
                            assistant_content.append({"type": "text", "text": accumulated_text})
                        for tb in tool_use_blocks:
                            assistant_content.append({
                                "type":  "tool_use",
                                "id":    tb["id"],
                                "name":  tb["name"],
                                "input": tb["input"],
                            })
                        messages.append({"role": "assistant", "content": assistant_content})

                        # Execute tools and stream status
                        tool_results = []
                        for tb in tool_use_blocks:
                            tools_called.append(tb["name"])
                            result_json = self._execute_tool(tb["name"], tb["input"], bundle)
                            tool_results.append({
                                "type":        "tool_result",
                                "tool_use_id": tb["id"],
                                "content":     result_json,
                            })
                            yield json.dumps({
                                "type":   "tool",
                                "name":   tb["name"],
                                "status": "done",
                            }) + "\n"

                        messages.append({"role": "user", "content": tool_results})
                        continue

                    break

        except Exception as exc:
            # Stream offline fallback as text
            reply, sources, offline_tools = self._offline_response(user_message, bundle)
            for word in reply.split(" "):
                yield json.dumps({"type": "text", "delta": word + " "}) + "\n"
            tools_called = offline_tools

        yield json.dumps({
            "type":    "sources",
            "sources": bundle.sources_used,
            "tools":   tools_called,
        }) + "\n"
        yield json.dumps({"type": "done"}) + "\n"
