# AI Financial Copilot — Frontend

Next.js 14 dashboard for the AI Financial Copilot backend.

## Tech Stack

| Layer | Library |
|---|---|
| Framework | Next.js 14 (Pages Router) |
| Styling | Tailwind CSS 3 with custom design system |
| State | Zustand (UI) · React Query (server) |
| Charts | Recharts |
| Auth | JWT cookies via Axios interceptors |
| Animations | Framer Motion (page-level) · CSS (micro) |
| Forms | React Hook Form (optional) |
| Uploads | React Dropzone |
| Toasts | React Hot Toast |
| Icons | Lucide React |
| Type checking | TypeScript (strict) |

## Quick Start

```bash
# 1 — Install dependencies
npm install

# 2 — Configure environment
cp .env.local.example .env.local
# Edit NEXT_PUBLIC_API_URL if your backend runs on a different port

# 3 — Start development server
npm run dev
# → http://localhost:3000

# 4 — Type check
npm run type-check
```

## Project Structure

```
frontend/
├── pages/
│   ├── _app.tsx              # Providers: QueryClient, AuthProvider, Toaster
│   ├── _document.tsx         # HTML shell with font preloads
│   ├── index.tsx             # Root redirect (token → dashboard, else → login)
│   ├── login.tsx             # Login page
│   ├── signup.tsx            # Registration (2-step)
│   └── dashboard/
│       ├── index.tsx         # Overview: KPIs, monthly chart, category donut, insights
│       ├── transactions.tsx  # Paginated table, filters, CSV upload
│       ├── subscriptions.tsx # Detected subscriptions, portfolio, upcoming charges
│       ├── predictions.tsx   # Balance + spending forecast with CI bands
│       ├── fraud.tsx         # Risk distribution, flagged transactions, signal breakdown
│       ├── insights.tsx      # Personalised insight feed with type filters
│       ├── health.tsx        # 8-dimension health score, radar chart, roadmap
│       └── settings.tsx      # Profile, income, password, danger zone
│
├── components/
│   ├── layout/
│   │   └── DashboardLayout.tsx   # Collapsible sidebar, top bar, mobile drawer
│   ├── ui/
│   │   └── index.tsx             # Card, StatTile, Badge, Skeleton, EmptyState, etc.
│   ├── charts/
│   │   ├── CategoryPieChart.tsx  # Reusable donut + legend
│   │   └── MonthlyTrendChart.tsx # Grouped bar + net line
│   ├── health/
│   │   └── HealthScoreRing.tsx   # Animated SVG score ring
│   ├── insights/
│   │   └── InsightFeedCard.tsx   # Single insight card (all 7 types)
│   └── upload/
│       └── CsvUploadZone.tsx     # Drag-and-drop CSV upload with result display
│
├── hooks/
│   └── useAnalytics.ts     # React Query hooks for all API endpoints
│
├── context/
│   └── AuthContext.tsx     # JWT auth state, login/logout, token refresh
│
├── lib/
│   ├── api.ts              # Typed Axios client — every backend endpoint
│   ├── utils.ts            # cn(), fmtCurrency(), fmtDate(), categoryColour(), etc.
│   └── store.ts            # Zustand UI store (date range, sidebar, preferences)
│
├── types/
│   └── index.ts            # TypeScript interfaces for all API entities
│
├── styles/
│   └── globals.css         # Tailwind base + component classes + animations
│
├── tailwind.config.js      # Full design system (60+ custom tokens)
├── tsconfig.json           # Strict TypeScript config with @/* path alias
└── next.config.js          # Next.js config
```

## Design System

### Colour Palette (dark theme)

| Token | Value | Usage |
|---|---|---|
| `surface.DEFAULT` | `#0b1120` | Page background |
| `surface.elevated` | `#111827` | Sidebar, header |
| `surface.card` | `#1a2235` | Card backgrounds |
| `surface.hover` | `#1f2d45` | Hover states, inputs |
| `surface.border` | `#2a3a54` | Borders |
| `brand.500` | `#22c55e` | Primary accent (emerald) |
| `accent.red` | `#ef4444` | Danger, spending |
| `accent.blue` | `#3b82f6` | Info, net balance |
| `accent.orange` | `#f97316` | Warning |
| `accent.yellow` | `#eab308` | Caution |

### Typography

| Font | Role | Variable |
|---|---|---|
| DM Sans | Body text, UI | `font-sans` |
| Syne | Headings, stat values | `font-display` |
| DM Mono | Numbers, amounts | `font-num` |
| IBM Plex Mono | Code, monospace | `font-mono` |

### Component Classes (globals.css)

```css
/* Cards */
.card          /* base card */
.card-hover    /* hoverable card with lift */
.card-glass    /* frosted glass card */

/* Buttons */
.btn-primary   /* filled brand button */
.btn-secondary /* outlined button */
.btn-ghost     /* text button */
.btn-danger    /* destructive button */
.btn-sm        /* small size modifier */
.btn-lg        /* large size modifier */

/* Inputs */
.input-base    /* standard form input */
.label         /* form label */

/* Badges */
.badge-green / .badge-red / .badge-yellow / .badge-blue / .badge-orange / .badge-muted

/* Skeletons */
.skeleton      /* shimmer loading placeholder */

/* Stat tiles */
.stat-tile     /* KPI card container */
.stat-value    /* large metric number */
.stat-label    /* small uppercase label */
.stat-delta-up / .stat-delta-down / .stat-delta-flat
```

## API Client Usage

All API calls go through `lib/api.ts`:

```typescript
import { analyticsApi, transactionApi, fraudApi } from "@/lib/api";

// Analytics summary (all charts + KPIs)
const summary = await analyticsApi.summary({ date_from: "2024-01-01" });

// Upload CSV
const result = await transactionApi.upload(file);

// Run fraud scan
const scan = await fraudApi.scan("medium");
```

## React Query Hooks

Pre-built hooks in `hooks/useAnalytics.ts`:

```typescript
import { useAnalyticsSummary, useHealthScore, useFraudScan } from "@/hooks/useAnalytics";

// In a component:
const { data, isLoading, error } = useAnalyticsSummary();
const { data: health }           = useHealthScore();
const { mutate: scanAll }        = useScanAll();
```

## Zustand Store

```typescript
import { useStore } from "@/lib/store";

const { dateRange, setDateRange, sidebarCollapsed } = useStore();
```

## Auth Flow

1. User logs in → `authApi.login()` → JWT stored in `access_token` cookie
2. Axios interceptor attaches `Bearer <token>` to every request
3. On 401, interceptor clears cookies and redirects to `/login`
4. `AuthContext` exposes `user`, `isAuthenticated`, `login()`, `logout()`
5. Protected pages check `useAuth().isAuthenticated` and redirect if needed

## Environment Variables

```env
NEXT_PUBLIC_API_URL=http://localhost:8000   # FastAPI backend URL
```

## Backend Connection

The frontend expects the FastAPI backend from this project running on port 8000.
Start the backend first:

```bash
cd ../backend
uvicorn main:app --reload --port 8000
```

Then start the frontend:
```bash
cd ../frontend
npm run dev
```

Default demo credentials (after seeding the DB):
- Email: `demo@financecopilot.app`
- Password: `demo1234`
