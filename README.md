# AI-Financial-Copilot
<div align="center">

# 🤖 AI Financial Copilot v2

**A full-stack AI-powered personal finance platform built for the Indian market.**

Analyse spending · detect subscriptions · forecast balance · flag fraud · chat with your data

[![FastAPI](https://img.shields.io/badge/FastAPI-0.111-009688?style=flat-square&logo=fastapi)](https://fastapi.tiangolo.com)
[![Next.js](https://img.shields.io/badge/Next.js-14-black?style=flat-square&logo=next.js)](https://nextjs.org)
[![Python](https://img.shields.io/badge/Python-3.11-3776AB?style=flat-square&logo=python)](https://python.org)
[![TypeScript](https://img.shields.io/badge/TypeScript-5-3178C6?style=flat-square&logo=typescript)](https://typescriptlang.org)
[![Claude](https://img.shields.io/badge/Claude-Sonnet_4-D4A017?style=flat-square)](https://anthropic.com)
[![License](https://img.shields.io/badge/license-MIT-green?style=flat-square)](LICENSE)

---

[Features](#-features) · [Architecture](#-architecture) · [Quick Start](#-quick-start) · [API](#-api-reference) · [Deploy](#-deployment) · [Dataset](#-sample-data)

</div>

---

## 🌟 Overview

AI Financial Copilot ingests your bank statements (CSV upload, SMS parsing, or manual entry), enriches every transaction with ML-powered categorisation and fraud scoring, then surfaces insights through a streaming AI assistant powered by Claude.

Upload a 6-month bank statement and within seconds you get:
- Spending breakdown across 10 categories with merchant-level drill-down
- 7+ detected recurring subscriptions with monthly cost and upcoming charge dates
- 30/60/90-day balance forecast with 80% confidence intervals from Prophet
- Fraud risk score on every transaction using a 10-signal ensemble detector
- An AI assistant that answers "how much did I spend on food last month?" by calling live analytics APIs — not hallucinating from static context

---

## ✨ Features

### 💳 Transaction Management
- **Multi-bank CSV upload** — auto-detects HDFC, SBI, ICICI, Axis, Kotak, Yes Bank, IndusInd, IDFC First Bank
- **SMS parsing** — extract transactions from UPI/bank SMS text
- **AI classification** — ML model assigns categories with confidence scores; manual corrections feed back into training
- **Pagination & filtering** — filter by category, merchant, date range, fraud flag

### 📊 Analytics Engine
- Category breakdown with month-over-month trend and merchant attribution
- Spending heatmap by day-of-week and time-of-day patterns
- Period-over-period comparison with delta percentages
- KPI tiles: total spent, income, net balance, savings rate

### 🔄 Subscription Detection
- Identifies recurring payments across 21+ known services (Netflix, Spotify, Amazon Prime…)
- Calculates monthly equivalent cost and income burden percentage
- Upcoming charge timeline for the next 30 days
- Churn detection — flags subscriptions that appear to have been cancelled
- Optimisation tips: "cancel unused · switch to annual · downgrade plan"

### 📈 Balance Forecasting
- Prophet model (falls back to linear OLS when data is sparse)
- 80% confidence interval shading with risk day highlighting
- Spending anomaly detection using z-score analysis
- Forecast horizons: 7 / 14 / 30 / 60 / 90 days

### 🛡️ Fraud Detection
- 10-signal rule-based detector: amount spike, new merchant, odd-hour, velocity burst, round large amount, keyword match, merchant mismatch, category anomaly, duplicate attempt, foreign pattern
- Isolation Forest ML layer for composite scoring
- Risk levels: none · low · medium · high · critical
- Per-transaction drill-down with triggered signals and evidence

### 🤖 AI Assistant (Streaming)
- Answers financial questions in natural language with live data
- **Intent classification** routes to relevant analytics APIs only — no hallucination
- **8 analytics tools** Claude can invoke: spending summary, category detail, monthly trends, top merchants, health score, subscriptions, recent transactions, fraud summary
- **SSE streaming** — tokens render word-by-word with live tool-call status indicators
- **Offline fallback** — rule-based responses when API is unavailable

### 💚 Financial Health Score
- 8-dimension scoring: savings rate, subscription burden, bill consistency, spending volatility, emergency fund, income stability, discretionary control, debt signals
- Letter grade A–F with percentile ranking
- Personalised improvement roadmap with estimated score gains

---

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                        User Browser                             │
│                    Next.js 14 Frontend                          │
│  Dashboard pages · React Query hooks · Axios API client         │
│  SSE streaming chat · Recharts visualisations                   │
└────────────────────────┬────────────────────────────────────────┘
                         │ HTTPS / SSE
┌────────────────────────▼────────────────────────────────────────┐
│                    FastAPI Backend                               │
│                                                                 │
│  ┌─────────────┐  ┌──────────────┐  ┌───────────────────────┐  │
│  │ 11 Routers  │  │ Service Layer │  │    ML Pipeline        │  │
│  │ auth        │  │ analytics     │  │ anomaly/              │  │
│  │ transactions│  │ health_engine │  │   signals.py (×10)    │  │
│  │ analytics   │  │ subscription  │  │   ensemble.py         │  │
│  │ health      │  │   _engine     │  │ forecasting/          │  │
│  │ subscriptions│ │ insight_engine│  │   prophet_model.py    │  │
│  │ predictions │  │ ai_assistant  │  │   linear_fallback.py  │  │
│  │ fraud       │  │ classifier    │  │ classifiers/          │  │
│  │ insights    │  │ upload/       │  │   NLP categoriser     │  │
│  │ chat        │  └──────────────┘  └───────────────────────┘  │
│  │ classify    │                                                 │
│  └─────────────┘                                                │
└──────────┬──────────────────────────┬───────────────────────────┘
           │                          │
┌──────────▼──────────┐   ┌──────────▼────────────┐
│  PostgreSQL          │   │  Anthropic Claude API  │
│  (Neon / local)      │   │  claude-sonnet-4       │
│  SQLAlchemy async    │   │  Tool use + streaming  │
│  Alembic migrations  │   └───────────────────────┘
└─────────────────────┘
```

### AI Assistant Request Flow

```
User question
    │
    ▼
classify_intent()       ← 7 intents, keyword matching
    │
    ▼
_build_bundle()         ← lazy-loads only relevant data modules
    │
    ▼
Claude tool-use loop    ← max 4 rounds, 8 tools available
    │  ┌──────────────────────────────────────┐
    │  │ get_spending_summary                 │
    │  │ get_category_detail                  │
    │  │ get_monthly_trends                   │
    │  │ get_top_merchants                    │
    │  │ get_financial_health_score           │
    │  │ get_subscriptions                    │
    │  │ get_recent_transactions              │
    │  │ get_fraud_summary                    │
    │  └──────────────────────────────────────┘
    ▼
Grounded answer → SSE stream → ChatWindow
```

---

## 🛠️ Tech Stack

| Layer | Technology |
|---|---|
| Frontend | Next.js 14, React 18, TypeScript, Tailwind CSS |
| State management | React Query v5, Zustand |
| Charts | Recharts |
| HTTP client | Axios (with token refresh + exponential backoff retry) |
| Backend | FastAPI 0.111, Python 3.11, Uvicorn |
| Database ORM | SQLAlchemy 2.0 async, Alembic |
| Database | PostgreSQL 15 (Neon) |
| ML — Forecasting | Prophet 1.1, scikit-learn (OLS fallback) |
| ML — Fraud | Isolation Forest + 10 rule-based signals |
| ML — Classify | Custom NLP classifier |
| AI | Anthropic Claude claude-sonnet-4, tool use, SSE streaming |
| Auth | JWT (HS256), bcrypt, refresh token rotation |
| Deployment | Vercel (frontend), Render (backend), Neon (DB) |

---

## 🚀 Quick Start

### Prerequisites

- Python 3.11+
- Node.js 18+
- PostgreSQL 15+ (or a [Neon](https://neon.tech) free account)
- Anthropic API key from [console.anthropic.com](https://console.anthropic.com)

### 1. Clone

```bash
git clone https://github.com/your-username/ai-finance-copilot.git
cd ai-finance-copilot
```

### 2. Backend

```bash
cd backend

# Create and activate virtual environment
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Configure environment
cp .env.example .env
# Edit .env — set DATABASE_URL and ANTHROPIC_API_KEY at minimum

# Run database migrations
alembic upgrade head

# Start the API
uvicorn main:app --reload --port 8000
```

API: `http://localhost:8000` · Swagger docs: `http://localhost:8000/docs`

### 3. Frontend

```bash
cd frontend

npm install

cp .env.example .env.local
# NEXT_PUBLIC_API_URL is already set to http://localhost:8000

npm run dev
# → http://localhost:3000
```

### 4. Load sample data

```bash
# Sign up at http://localhost:3000, then upload a dataset
curl -X POST http://localhost:8000/api/transactions/upload \
  -H "Authorization: Bearer <your-token>" \
  -F "file=@datasets/primary_user_6mo.csv"
```

---

## 🔧 Environment Variables

### Backend (`backend/.env`)

```env
# ── Required ──────────────────────────────────────────
DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/finance_copilot
SECRET_KEY=<output of: openssl rand -hex 32>
ANTHROPIC_API_KEY=sk-ant-...

# ── App behaviour ──────────────────────────────────────
APP_ENV=development           # development | staging | production
DEBUG=true                    # MUST be false in production
ALLOWED_ORIGINS=http://localhost:3000

# ── Optional tuning ───────────────────────────────────
DB_POOL_SIZE=10
ACCESS_TOKEN_EXPIRE_MINUTES=60
REFRESH_TOKEN_EXPIRE_DAYS=7
LLM_MODEL=claude-sonnet-4-20250514
LLM_MAX_TOKENS=512
```

### Frontend (`frontend/.env.local`)

```env
NEXT_PUBLIC_API_URL=http://localhost:8000
```

---

## 📁 Project Structure

```
ai-finance-copilot/
├── backend/
│   ├── main.py                    # FastAPI app factory + lifespan
│   ├── requirements.txt
│   ├── alembic.ini
│   ├── core/
│   │   ├── config.py              # Pydantic-settings, production validators
│   │   ├── security.py            # JWT encode/decode, bcrypt
│   │   └── exceptions.py          # Global exception handlers
│   ├── models/
│   │   ├── transaction.py         # Category enum, TransactionType, ORM model
│   │   ├── subscription.py
│   │   └── schemas.py             # 40+ Pydantic request/response schemas
│   ├── api/routes/
│   │   ├── auth.py                # 17 auth endpoints
│   │   ├── transactions.py        # CRUD + CSV upload + SMS parse
│   │   ├── analytics.py           # 14 analytics endpoints
│   │   ├── health_score.py        # 8 health endpoints
│   │   ├── subscriptions.py       # 14 subscription endpoints
│   │   ├── predictions.py         # 12 forecast endpoints
│   │   ├── fraud.py               # 10 fraud endpoints
│   │   ├── insights_v2.py         # 9 insight endpoints
│   │   └── chat.py                # AI assistant — JSON + SSE streaming
│   ├── services/
│   │   ├── ai_assistant.py        # Claude tool-use loop, intent routing, SSE
│   │   ├── analytics.py           # Spend aggregation engine
│   │   ├── health_engine/         # 8-dimension health scorer
│   │   ├── insight_engine/        # 8 insight generators
│   │   ├── subscription_engine/   # Recurring payment detector
│   │   └── upload/                # CSV parser + 8 bank profile auto-detect
│   └── ml/
│       ├── anomaly/
│       │   ├── signals.py         # 10 independent fraud signal detectors
│       │   ├── ensemble.py        # Weighted ensemble + Isolation Forest
│       │   └── reporter.py        # Portfolio-level fraud report
│       └── forecasting/
│           ├── prophet_model.py
│           ├── linear_fallback.py
│           └── balance_predictor.py
│
├── frontend/
│   ├── pages/dashboard/
│   │   ├── index.tsx              # Overview: KPIs, charts, insights
│   │   ├── transactions.tsx       # Paginated table + CSV upload
│   │   ├── subscriptions.tsx      # Portfolio + timeline + alerts
│   │   ├── predictions.tsx        # Balance forecast chart
│   │   ├── fraud.tsx              # Risk dashboard
│   │   ├── health.tsx             # 8-dimension score + roadmap
│   │   └── chat.tsx               # Full-page AI assistant
│   ├── components/
│   │   ├── chat/ChatWindow.tsx    # SSE streaming, markdown, tool status pills
│   │   ├── upload/BankStatementUploader.tsx
│   │   └── predictions/BalanceForecastChart.tsx
│   ├── lib/
│   │   ├── api.ts                 # 11 typed API namespaces
│   │   ├── apiClient.ts           # Axios + token refresh queue + retry backoff
│   │   ├── apiError.ts            # Discriminated union error types
│   │   └── queryClient.ts         # Singleton React Query client
│   └── hooks/useApi.ts            # 44 React Query hooks, optimistic updates
│
├── datasets/                      # 6 test CSV files (see Sample Data)
└── deploy/
    ├── vercel.json
    ├── render.yaml
    ├── neon-setup.sql
    └── DEPLOY.md
```

---

## 📡 API Reference

Base URL: `http://localhost:8000` · Docs: `/docs`

All protected endpoints require `Authorization: Bearer <token>`.

### Authentication

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/auth/signup` | Create account |
| `POST` | `/api/auth/login` | Sign in → JWT pair |
| `POST` | `/api/auth/refresh` | Rotate access token |
| `GET`  | `/api/auth/me` | Current user profile |
| `POST` | `/api/auth/logout` | Invalidate refresh token |

### Transactions

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET`  | `/api/transactions/` | Paginated list with filters |
| `POST` | `/api/transactions/upload` | Upload bank statement CSV |
| `POST` | `/api/transactions/upload/preview` | Preview parse without saving |
| `GET`  | `/api/transactions/upload/formats` | Supported bank formats |
| `PATCH`| `/api/transactions/{id}` | Update category / notes |
| `DELETE`| `/api/transactions/` | Bulk delete by IDs |

### AI Chat

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/chat/` | Standard JSON response |
| `POST` | `/api/chat/stream` | SSE token streaming |
| `GET`  | `/api/chat/capabilities` | Tool registry + intent routing |
| `GET`  | `/api/chat/suggested-questions` | Personalised starter questions |

**SSE Event protocol** (`/api/chat/stream`):
```jsonc
{"type": "tool",    "name": "get_spending_summary", "status": "calling"}
{"type": "tool",    "name": "get_spending_summary", "status": "done"}
{"type": "text",    "delta": "You spent "}
{"type": "sources", "sources": ["analytics"], "tools": ["get_spending_summary"]}
{"type": "done"}
```

### Other Routers

| Router | Prefix | Key endpoints |
|--------|--------|--------------|
| Analytics | `/api/analytics/` | summary, kpi, categories, monthly, merchants, charts |
| Health Score | `/api/health/` | score, summary, dimensions, roadmap, trend |
| Subscriptions | `/api/subscriptions/` | portfolio, detect, sync, upcoming, alerts |
| Predictions | `/api/predictions/` | latest, run, balance, spending, risk-days |
| Fraud | `/api/fraud/` | scan, flagged, transaction/{id}, rescan, scan-all |
| Insights | `/api/insights/` | generate, profile, savings, trends, feed |
| Classify | `/api/classify/` | single, batch, feedback |

---

## 🚢 Deployment

**Stack:** Vercel (frontend) · Render (backend) · Neon PostgreSQL

```bash
# 1. Create Neon project at neon.tech — copy connection strings
# 2. Push repo to GitHub — Render auto-detects render.yaml on connect
# 3. Set the 4 required env vars in Render dashboard (below)
# 4. Deploy frontend
cd frontend && vercel --prod
```

**4 env vars to set in Render dashboard:**

```
DATABASE_URL       postgresql+asyncpg://...@ep-xxx-pooler.region.aws.neon.tech/...?sslmode=require
ANTHROPIC_API_KEY  sk-ant-...
SECRET_KEY         <openssl rand -hex 32>
ALLOWED_ORIGINS    https://your-app.vercel.app
```

**1 env var to set in Vercel:**

```
NEXT_PUBLIC_API_URL  https://finance-copilot-api.onrender.com
```

Everything else is pre-configured in `render.yaml`. Alembic migrations run automatically as a Render worker after each deploy.

See [`deploy/DEPLOY.md`](deploy/DEPLOY.md) for the complete step-by-step guide with database index setup, CORS configuration, and optional GitHub Actions CI/CD.

---

## 🗃️ Sample Data

Six datasets in `datasets/` cover every test scenario:

| File | Rows | Tests |
|------|------|-------|
| `primary_user_6mo.csv` | 657 | All 10 categories, 7 monthly subscriptions |
| `subscription_heavy_4mo.csv` | 144 | 21 subscription brands, high burden threshold |
| `fraud_patterns.csv` | 30 | 5 embedded fraud signal types (spike, velocity, odd-hour…) |
| `prediction_12mo.csv` | 379 | 12 months with 5% MoM spend growth — trend detection |
| `hdfc_format.csv` | 62 | Native HDFC bank export columns |
| `icici_format.csv` | 46 | Native ICICI bank export columns |
| `combined_all.csv` | 831 | All datasets merged — full demo account seed |

---

## 🧪 Testing

```bash
# Backend — 20+ test files, 80+ tests each in fraud/insight modules
cd backend
pytest tests/ -v --tb=short

# Frontend type checking
cd frontend && npm run type-check
npm run lint
```

---

## 🔐 Security Notes

- Passwords hashed with bcrypt (cost 12)
- JWT access tokens expire in 60 min; refresh tokens rotate on each use (7-day window)
- CORS restricted to explicit origin allowlist
- Rate limiting: 5 login attempts, 10 file uploads per hour
- Production validators reject `DEBUG=true`, weak `SECRET_KEY`, or missing HTTPS

---

## 📄 License

MIT — see [LICENSE](LICENSE) for details.

---

<div align="center">

Built with [FastAPI](https://fastapi.tiangolo.com) · [Next.js](https://nextjs.org) · [Claude](https://anthropic.com) · [Neon](https://neon.tech)

</div>
