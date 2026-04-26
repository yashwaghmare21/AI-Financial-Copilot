"""
api/routes/chat.py — AI financial assistant endpoints.

Routes
──────
POST /api/chat/              Standard request/response (JSON)
POST /api/chat/stream        Server-Sent Events (streaming tokens)
GET  /api/chat/history       Paginated conversation history
GET  /api/chat/capabilities  List available tools and intent categories
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.middleware.auth import get_current_user
from db.session import get_db
from models.schemas import ChatMessage, ChatRequest, ChatResponse
from models.transaction import Transaction
from models.user import User
from services.ai_assistant import (
    FinancialAssistant,
    ALL_TOOLS,
    INTENT_TOOL_MAP,
    Intent,
    classify_intent,
)

router = APIRouter(prefix="/api/chat", tags=["AI Assistant"])

# ── Request / response schemas ────────────────────────────────────────────────

class ChatRequestV2(BaseModel):
    """Extended chat request with optional metadata."""
    message:        str                = Field(min_length=1, max_length=2000)
    history:        list[ChatMessage]  = Field(default=[], max_length=20)
    stream:         bool               = Field(default=False, description="Use SSE streaming")
    max_tokens:     Optional[int]      = Field(default=None, ge=64, le=2048)


class ChatResponseV2(BaseModel):
    reply:          str
    sources:        list[str]  = []
    tools_called:   list[str]  = []
    intent:         str        = "general"
    latency_ms:     Optional[int] = None


class ChatCapabilities(BaseModel):
    tools:          list[dict]
    intent_routing: dict[str, list[str]]
    model:          str
    max_history:    int


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _get_user_transactions(
    user_id: int, db: AsyncSession
) -> list[Transaction]:
    result = await db.execute(
        select(Transaction).where(Transaction.user_id == user_id)
    )
    return result.scalars().all()


# ─────────────────────────────────────────────────────────────────────────────
# ROUTES
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/", response_model=ChatResponseV2)
async def chat(
    payload:      ChatRequestV2,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Chat with the AI financial assistant (standard JSON response).

    The assistant:
    1. Classifies your question's intent
    2. Selects the relevant analytics tools for that intent
    3. Calls Claude, which invokes those tools as needed
    4. Returns a grounded natural-language answer with source attribution

    Set `stream: true` to get the same response via SSE instead.
    """
    import time
    t0 = time.monotonic()

    transactions = await _get_user_transactions(current_user.id, db)
    intent       = classify_intent(payload.message)
    assistant    = FinancialAssistant()

    reply, sources, tools_called = await assistant.respond(
        user_message = payload.message,
        history      = payload.history,
        transactions = transactions,
        user         = current_user,
    )

    latency_ms = int((time.monotonic() - t0) * 1000)

    return ChatResponseV2(
        reply        = reply,
        sources      = sources,
        tools_called = tools_called,
        intent       = intent.name.lower(),
        latency_ms   = latency_ms,
    )


@router.post("/stream")
async def chat_stream(
    payload:      ChatRequestV2,
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Streaming chat endpoint (Server-Sent Events).

    Each SSE event is a JSON object:
      `{"type": "text",    "delta": "word "}`         — text token
      `{"type": "tool",    "name": "...", "status": "calling|done"}`
      `{"type": "sources", "sources": [...], "tools": [...]}`
      `{"type": "done"}`
      `{"type": "error",   "message": "..."}`

    Consume with:
      const es = new EventSource('/api/chat/stream', {method:'POST', ...});
      es.onmessage = (e) => { const ev = JSON.parse(e.data); ... };
    """
    transactions = await _get_user_transactions(current_user.id, db)
    assistant    = FinancialAssistant()

    async def event_generator():
        try:
            async for chunk in assistant.respond_streaming(
                user_message = payload.message,
                history      = payload.history,
                transactions = transactions,
                user         = current_user,
            ):
                yield f"data: {chunk}\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)})}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type = "text/event-stream",
        headers    = {
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",   # disable nginx buffering
            "Connection": "keep-alive",
        },
    )


@router.get("/capabilities", response_model=ChatCapabilities)
async def get_capabilities(
    _: User = Depends(get_current_user),
):
    """
    Returns the assistant's tool registry and intent routing table.
    Useful for building the frontend chat UI.
    """
    from core.config import settings

    return ChatCapabilities(
        tools        = [
            {
                "name":        t["name"],
                "description": t["description"],
                "parameters":  list(t["input_schema"].get("properties", {}).keys()),
            }
            for t in ALL_TOOLS
        ],
        intent_routing = {
            intent.name.lower(): tools
            for intent, tools in INTENT_TOOL_MAP.items()
        },
        model        = settings.llm_model,
        max_history  = FinancialAssistant.HISTORY_WINDOW,
    )


@router.get("/suggested-questions")
async def suggested_questions(
    current_user: User         = Depends(get_current_user),
    db:           AsyncSession = Depends(get_db),
):
    """
    Returns personalised suggested questions based on the user's data.
    These are displayed as chips in the chat UI on first load.
    """
    transactions = await _get_user_transactions(current_user.id, db)

    base = [
        "How much did I spend this month?",
        "What's my financial health score?",
        "Show me my top spending categories.",
        "Do I have any flagged transactions?",
    ]

    if transactions:
        from services.analytics import compute_analytics
        a = compute_analytics(transactions)

        dynamic = []
        if a.top_category and a.top_category != "N/A":
            dynamic.append(f"How much have I spent on {a.top_category}?")
        if a.monthly_trends and len(a.monthly_trends) >= 2:
            dynamic.append("Has my spending increased compared to last month?")
        dynamic.append("What subscriptions am I paying for?")
        dynamic.append("Which merchant do I spend the most at?")

        return {"questions": (dynamic + base)[:6]}

    return {"questions": base[:4]}
