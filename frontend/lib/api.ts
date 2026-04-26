/**
 * lib/api.ts — Fully typed API namespaces for every FastAPI endpoint.
 *
 * Each namespace mirrors a backend router. All functions are typed
 * against the interfaces in types/index.ts.
 *
 * Import pattern:
 *   import { authApi, transactionApi, analyticsApi } from "@/lib/api";
 *
 * Every function throws a normalized ApiError from apiError.ts.
 * Callers can use parseApiError() to discriminate the shape.
 */
import { get, post, patch, del, upload, upload as uploadFn } from "@/lib/apiClient";
import type {
  User, TokenPairResponse, LoginPayload, SignupPayload,
  Transaction, TransactionPage, TransactionFilters, UploadResult,
  AnalyticsSummary,
  HealthReport,
  Subscription, DetectedSubscription, SubscriptionPortfolio,
  ForecastResult,
  InsightBatch,
  InsightCard,
  FraudPortfolio, FraudResult,
  ClassifyResponse,
  MessageResponse,
} from "@/types";
import type { UploadOptions } from "@/lib/apiClient";

// ─────────────────────────────────────────────────────────────────────────────
// Auth  — /api/auth/
// ─────────────────────────────────────────────────────────────────────────────

export const authApi = {
  /** Create a new account; returns JWT pair */
  signup: (d: SignupPayload) =>
    post<TokenPairResponse>("/api/auth/signup", d),

  /** Sign in with email + password */
  login: (d: LoginPayload) =>
    post<TokenPairResponse>("/api/auth/login", d),

  /** Exchange a refresh token for a new pair */
  refresh: (refreshToken: string) =>
    post<TokenPairResponse>("/api/auth/refresh", { refresh_token: refreshToken }),

  /** Current user profile */
  me: () => get<User>("/api/auth/me"),

  /** Update profile fields (partial) */
  update: (d: Partial<Pick<User, "full_name" | "monthly_income" | "currency" | "savings_goal" | "timezone">>) =>
    patch<User>("/api/auth/me", d),

  /** Change password */
  changePassword: (d: { current_password: string; new_password: string }) =>
    post<MessageResponse>("/api/auth/change-password", d),

  /** Invalidate one refresh token */
  logout: (refreshToken: string) =>
    post<MessageResponse>("/api/auth/logout", { refresh_token: refreshToken }),

  /** Invalidate ALL refresh tokens for this user */
  logoutAll: () =>
    post<MessageResponse>("/api/auth/logout-all"),

  /** List active sessions */
  sessions: () =>
    get<unknown[]>("/api/auth/sessions"),

  /** Send password-reset email */
  forgotPassword: (email: string) =>
    post<MessageResponse>("/api/auth/forgot-password", { email }),

  /** Complete password reset */
  resetPassword: (token: string, newPassword: string) =>
    post<MessageResponse>("/api/auth/reset-password", {
      token,
      new_password: newPassword,
    }),

  /** Verify email address */
  verifyEmail: (token: string) =>
    post<MessageResponse>("/api/auth/verify-email", { token }),

  /** Soft-delete account */
  deactivate: () =>
    post<MessageResponse>("/api/auth/deactivate"),
};

// ─────────────────────────────────────────────────────────────────────────────
// Transactions  — /api/transactions/
// ─────────────────────────────────────────────────────────────────────────────

export const transactionApi = {
  /** Paginated, filterable transaction list */
  list: (filters?: TransactionFilters) =>
    get<TransactionPage>("/api/transactions/", { params: filters }),

  /** Fetch a single transaction */
  get: (id: number) =>
    get<Transaction>(`/api/transactions/${id}`),

  /** Manually create a transaction */
  create: (d: Omit<Transaction, "id" | "user_id" | "created_at" | "updated_at" | "ai_confidence" | "classification_method" | "fraud_score" | "fraud_flags" | "is_flagged">) =>
    post<Transaction>("/api/transactions/", d),

  /** Update category / notes / tags etc. */
  update: (id: number, d: Partial<Pick<Transaction, "category" | "merchant" | "description" | "notes" | "tags" | "sub_category">>) =>
    patch<Transaction>(`/api/transactions/${id}`, d),

  /** Delete one transaction */
  delete: (id: number) =>
    del<void>(`/api/transactions/${id}`),

  /** Bulk delete by IDs */
  bulkDelete: (ids: number[]) =>
    del<MessageResponse>("/api/transactions/", { data: { ids } }),

  /** Quick count + total summary */
  stats: () =>
    get<{ total: number; debits: number; credits: number; flagged: number }>("/api/transactions/stats/summary"),

  /**
   * Upload a bank statement CSV.
   * Reports byte-level progress via onProgress(0–100).
   */
  upload: (file: File, options?: UploadOptions) =>
    uploadFn<UploadResult>("/api/transactions/upload", file, "file", options),

  /** Preview CSV parse without committing to DB */
  preview: (file: File) =>
    upload<{
      preview: Array<{
        row_number: number;
        date: string;
        description: string;
        merchant: string | null;
        amount: number;
        transaction_type: "debit" | "credit";
        category: string;
        confidence: number;
      }>;
      summary: {
        bank_detected: string;
        total_rows: number;
      };
    }>("/api/transactions/upload/preview", file),

  /** List supported bank statement formats */
  formats: () =>
    get<{
      formats: Array<{
        key: string;
        bank_name: string;
        required_cols: string[];
        currency: string;
      }>;
    }>("/api/transactions/upload/formats"),

  /** Parse an SMS string into a transaction */
  parseSms: (smsText: string, sentAt?: string) =>
    post<Transaction>("/api/transactions/parse-sms", { sms_text: smsText, sent_at: sentAt }),
};

// ─────────────────────────────────────────────────────────────────────────────
// Analytics  — /api/analytics/
// ─────────────────────────────────────────────────────────────────────────────

interface DateRangeParams {
  date_from?: string;
  date_to?:   string;
}

export const analyticsApi = {
  /** Full analytics summary with categories, monthly trends, merchants */
  summary: (params?: DateRangeParams & { include_charts?: boolean }) =>
    get<AnalyticsSummary>("/api/analytics/summary", { params }),

  /** Lightweight KPI numbers (fast) */
  kpi: (params?: DateRangeParams) =>
    get<{
      total_spent:    number;
      total_income:   number;
      net_balance:    number;
      savings_rate:   number;
      top_category:   string;
      transaction_count: number;
    }>("/api/analytics/kpi", { params }),

  /** Category breakdown only */
  categories: (params?: DateRangeParams) =>
    get<{ categories: Record<string, import("@/types").CategoryBreakdown> }>(
      "/api/analytics/categories", { params }
    ),

  /** Month-by-month totals */
  monthly: (params?: DateRangeParams) =>
    get<{ monthly: import("@/types").MonthlyData[] }>("/api/analytics/monthly", { params }),

  /** Top merchants by spend */
  merchants: (params?: DateRangeParams & { top_n?: number }) =>
    get<{ merchants: import("@/types").MerchantStat[] }>("/api/analytics/merchants", { params }),

  /** Daily spend map (date → amount) */
  daily: (params?: DateRangeParams) =>
    get<{ daily: Record<string, number> }>("/api/analytics/daily", { params }),

  /** Behavioural patterns (day-of-week, streak) */
  patterns: (params?: DateRangeParams) =>
    get<import("@/types").PatternData>("/api/analytics/patterns", { params }),

  /** All chart payloads in one request */
  charts: (params?: DateRangeParams) =>
    get<import("@/types").ChartPayloads>("/api/analytics/charts", { params }),

  /** Single chart payload by name */
  chart: (name: string, params?: DateRangeParams) =>
    get<import("@/types").ChartPayloads>(`/api/analytics/charts/${name}`, { params }),

  /** Period-over-period comparison */
  comparison: (params?: DateRangeParams) =>
    get<import("@/types").ComparisonData | null>("/api/analytics/comparison", { params }),

  /** Analytics-generated insights */
  insights: () =>
    get<unknown>("/api/analytics/insights"),
};

// ─────────────────────────────────────────────────────────────────────────────
// Health Score  — /api/health/
// ─────────────────────────────────────────────────────────────────────────────

export const healthApi = {
  /** Full 8-dimension report with radar data and improvement roadmap */
  score: () =>
    get<HealthReport>("/api/health/score"),

  /** Lightweight summary for header cards */
  summary: () =>
    get<{
      score:      number;
      grade:      string;
      status:     string;
      percentile: number;
      top_actions: Array<{ icon: string; title: string; potential_gain: number }>;
    }>("/api/health/summary"),

  /** Individual dimension breakdowns */
  dimensions: () =>
    get<{ dimensions: import("@/types").DimensionResult[] }>("/api/health/dimensions"),

  /** Ranked improvement roadmap */
  roadmap: () =>
    get<{ actions: import("@/types").ImprovementAction[] }>("/api/health/roadmap"),

  /** Monthly health score trend */
  trend: () =>
    get<{ trend: import("@/types").MonthlyHealthSnapshot[] }>("/api/health/trend"),

  /** All health chart payloads */
  charts: () =>
    get<import("@/types").ChartPayloads>("/api/health/charts"),

  /** Single health chart */
  chart: (name: string) =>
    get<import("@/types").ChartPayloads>(`/api/health/charts/${name}`),
};

// ─────────────────────────────────────────────────────────────────────────────
// Subscriptions  — /api/subscriptions/
// ─────────────────────────────────────────────────────────────────────────────

export const subscriptionApi = {
  /** Confirmed subscriptions in the DB */
  list: (activeOnly = true) =>
    get<Subscription[]>("/api/subscriptions/", { params: { active_only: activeOnly } }),

  /** Lightweight count + cost summary */
  summary: () =>
    get<{
      total_monthly: number;
      total_annual:  number;
      active_count:  number;
      burden_level:  string;
    }>("/api/subscriptions/summary"),

  /** Full portfolio analysis with categories, upcoming, alerts, tips */
  portfolio: () =>
    get<SubscriptionPortfolio>("/api/subscriptions/portfolio"),

  /** Detect recurring payments from transaction history */
  detect: (minConfidence = 0.55) =>
    get<{ detected: DetectedSubscription[]; total: number }>(
      "/api/subscriptions/detect",
      { params: { min_confidence: minConfidence } }
    ),

  /** Sync detected → DB (create/update) */
  sync: () =>
    post<{ created: number; updated: number; message: string }>("/api/subscriptions/sync"),

  /** Upcoming charges in the next N days */
  upcoming: (days = 30) =>
    get<{ charges: import("@/types").UpcomingCharge[]; total: number }>(
      "/api/subscriptions/upcoming",
      { params: { days } }
    ),

  /** Active cost alerts */
  alerts: () =>
    get<{ alerts: import("@/types").CostAlert[] }>("/api/subscriptions/alerts"),

  /** Subscriptions that appear cancelled */
  churned: () =>
    get<{ churned: DetectedSubscription[] }>("/api/subscriptions/churned"),

  /** Get one subscription by ID */
  get: (id: number) =>
    get<Subscription>(`/api/subscriptions/${id}`),

  /** Manually add a subscription */
  create: (d: Partial<Subscription>) =>
    post<Subscription>("/api/subscriptions/", d),

  /** Update subscription fields */
  update: (id: number, d: Partial<Subscription>) =>
    patch<Subscription>(`/api/subscriptions/${id}`, d),

  /** Mark as cancelled */
  cancel: (id: number) =>
    post<Subscription>(`/api/subscriptions/${id}/cancel`),

  /** Confirm a detected subscription */
  confirm: (id: number) =>
    post<Subscription>(`/api/subscriptions/${id}/confirm`),

  /** Delete from DB */
  delete: (id: number) =>
    del<void>(`/api/subscriptions/${id}`),
};

// ─────────────────────────────────────────────────────────────────────────────
// Predictions  — /api/predictions/
// ─────────────────────────────────────────────────────────────────────────────

export const predictionApi = {
  /** Latest cached forecast (runs fresh if stale or forced) */
  latest: (horizonDays = 30, forceRefresh = false) =>
    get<ForecastResult>("/api/predictions/latest", {
      params: { horizon_days: horizonDays, force_refresh: forceRefresh },
    }),

  /** Force a new forecast run */
  run: (horizonDays = 30) =>
    post<ForecastResult>(`/api/predictions/run?horizon_days=${horizonDays}`),

  /** Spending-only forecast */
  spending: (horizonDays = 30) =>
    get<Pick<ForecastResult, "spending_forecast">>("/api/predictions/spending", {
      params: { horizon_days: horizonDays },
    }),

  /** Balance-only forecast */
  balance: (horizonDays = 30) =>
    get<Pick<ForecastResult, "balance_forecast">>("/api/predictions/balance", {
      params: { horizon_days: horizonDays },
    }),

  /** All prediction chart payloads */
  charts: (horizonDays = 30) =>
    get<import("@/types").ChartPayloads>("/api/predictions/charts", {
      params: { horizon_days: horizonDays },
    }),

  /** Historical spending anomalies */
  anomalies: (thresholdZ = 2.0) =>
    get<{ anomalies: import("@/types").SpendingAnomaly[] }>("/api/predictions/anomalies", {
      params: { threshold_z: thresholdZ },
    }),

  /** High-spend risk days in the forecast window */
  riskDays: (horizonDays = 30) =>
    get<{ risk_days: import("@/types").RiskDay[] }>("/api/predictions/risk-days", {
      params: { horizon_days: horizonDays },
    }),

  /** Past forecast accuracy metrics */
  accuracy: () =>
    get<unknown>("/api/predictions/accuracy"),

  /** Forecast history list */
  history: (limit = 10) =>
    get<unknown[]>("/api/predictions/", { params: { limit } }),

  /** Delete a stored forecast */
  delete: (id: number) =>
    del<void>(`/api/predictions/${id}`),
};

// ─────────────────────────────────────────────────────────────────────────────
// Insights  — /api/insights/
// ─────────────────────────────────────────────────────────────────────────────

export const insightApi = {
  /** Generate fresh ranked insights (not persisted) */
  generate: (maxInsights = 12, withForecast = false) =>
    get<InsightBatch>("/api/insights/generate", {
      params: { max_insights: maxInsights, with_forecast: withForecast },
    }),

  /** Financial behaviour profile + ML persona */
  profile: () =>
    get<{
      persona:           string;
      ml_classification: unknown;
      savings_rate:      number;
      top_category:      string | null;
      insights:          InsightCard[];
    }>("/api/insights/profile"),

  /** Savings + investment recommendations */
  savings: () =>
    get<{ insights: InsightCard[]; recommendations: unknown; profile: unknown }>(
      "/api/insights/savings"
    ),

  /** Category-specific insights */
  categories: () =>
    get<{ insights: InsightCard[]; data_window: string }>("/api/insights/categories"),

  /** Month-over-month trend insights */
  trends: () =>
    get<{ insights: InsightCard[]; data_window: string }>("/api/insights/trends"),

  /** Behaviour and habit insights */
  behaviour: () =>
    get<{ insights: InsightCard[]; profile: unknown }>("/api/insights/behaviour"),

  /** Fraud insights (delegates to fraud module) */
  fraud: () =>
    get<unknown>("/api/insights/fraud"),

  /** Generate and persist to the financial_insights table */
  persist: (maxInsights = 10) =>
    post<MessageResponse>(`/api/insights/persist?max_insights=${maxInsights}`),

  /** Paginated DB feed */
  feed: (params?: {
    page?:         number;
    page_size?:    number;
    insight_type?: string;
    unread_only?:  boolean;
  }) =>
    get<{
      items:     InsightCard[];
      total:     number;
      page:      number;
      page_size: number;
      has_next:  boolean;
    }>("/api/insights/feed", { params }),
};

// ─────────────────────────────────────────────────────────────────────────────
// Fraud Detection  — /api/fraud/
// ─────────────────────────────────────────────────────────────────────────────

export const fraudApi = {
  /** Full portfolio scan: risk distribution, top flagged, charts */
  scan: (minRisk: "none" | "low" | "medium" | "high" | "critical" = "low") =>
    get<{
      portfolio:   FraudPortfolio;
      results:     FraudResult[];
      top_flagged: FraudResult[];
      top_signals: Array<{ signal: string; count: number; pct: number }>;
      charts:      import("@/types").ChartPayloads;
      ml_available: boolean;
      scored_at:   string;
    }>("/api/fraud/scan", { params: { min_risk: minRisk } }),

  /** Only flagged transactions at or above risk level */
  flagged: (riskLevel: "medium" | "high" | "critical" = "medium") =>
    get<{ flagged: FraudResult[]; total: number; amounts: { total: number; critical: number } }>(
      "/api/fraud/flagged",
      { params: { risk_level: riskLevel } }
    ),

  /** Score a single transaction with full signal detail */
  transaction: (id: number) =>
    get<{ result: FraudResult; context: unknown }>(`/api/fraud/transaction/${id}`),

  /** Re-score one transaction and persist new score */
  rescan: (id: number) =>
    post<MessageResponse>(`/api/fraud/rescan/${id}`),

  /** Re-score ALL transactions and persist */
  scanAll: () =>
    post<MessageResponse>("/api/fraud/scan-all"),

  /** Lightweight counts for header cards */
  summary: () =>
    get<{
      total_scored:    number;
      flagged_count:   number;
      critical_count:  number;
      high_count:      number;
      flagged_amount:  number;
      risk_summary:    string;
      ml_available:    boolean;
    }>("/api/fraud/summary"),

  /** All 4 fraud chart payloads */
  charts: () =>
    get<import("@/types").ChartPayloads>("/api/fraud/charts"),

  /** Single fraud chart */
  chart: (name: "risk_donut" | "score_histogram" | "signal_bar" | "monthly_trend") =>
    get<import("@/types").ChartPayloads>(`/api/fraud/charts/${name}`),

  /** Documentation for all 10 signal detectors */
  signals: () =>
    get<{ signals: Array<{ name: string; label: string; description: string; weight: number }>; total: number }>(
      "/api/fraud/signals"
    ),

  /** Current detection thresholds and ML config */
  settings: () =>
    get<{
      flag_threshold: number;
      risk_levels:    Record<string, string>;
      ml_model:       { type: string; available: boolean; contamination: number };
    }>("/api/fraud/settings"),
};

// ─────────────────────────────────────────────────────────────────────────────
// Classification  — /api/classify/
// ─────────────────────────────────────────────────────────────────────────────

export const classifyApi = {
  /** Classify a single transaction description */
  single: (d: { description: string; merchant?: string }) =>
    post<ClassifyResponse>("/api/classify/single", d),

  /** Classify a batch of descriptions */
  batch: (items: Array<{ description: string; merchant?: string; id?: string }>) =>
    post<{ results: ClassifyResponse[]; total: number }>("/api/classify/batch", items),

  /** Submit a correction for model retraining */
  feedback: (d: {
    description:        string;
    merchant?:          string;
    predicted_category: string;
    correct_category:   string;
  }) => post<MessageResponse>("/api/classify/feedback", d),

  /** Classifier metadata */
  info: () =>
    get<unknown>("/api/classify/info"),

  /** All valid categories */
  categories: () =>
    get<unknown[]>("/api/classify/categories"),
};

// ─────────────────────────────────────────────────────────────────────────────
// Financial Insights (persisted)  — /api/financial-insights/
// ─────────────────────────────────────────────────────────────────────────────

export const financialInsightApi = {
  /** List persisted insights with filters */
  list: (params?: { severity?: string; source?: string; unread_only?: boolean }) =>
    get<InsightCard[]>("/api/financial-insights/", { params }),

  /** Generate + persist fresh insights */
  generate: () =>
    post<MessageResponse>("/api/financial-insights/generate"),

  /** Get one insight by ID */
  get: (id: number) =>
    get<InsightCard>(`/api/financial-insights/${id}`),

  /** Mark one or more as read */
  markRead: (ids: number[]) =>
    post<MessageResponse>("/api/financial-insights/mark-read", { ids }),

  /** Dismiss one insight */
  dismiss: (id: number) =>
    post<MessageResponse>(`/api/financial-insights/${id}/dismiss`),

  /** Hard-delete one insight */
  delete: (id: number) =>
    del<void>(`/api/financial-insights/${id}`),

  /** Unread badge count */
  unreadCount: () =>
    get<{ count: number }>("/api/financial-insights/unread-count"),
};

// ─────────────────────────────────────────────────────────────────────────────
// AI Chat  — /api/chat/
// ─────────────────────────────────────────────────────────────────────────────

export const chatApi = {
  /** Standard JSON chat (non-streaming) */
  send: (
    message: string,
    history: Array<{ role: "user" | "assistant"; content: string }>
  ) =>
    post<{
      reply:        string;
      sources:      string[];
      tools_called: string[];
      intent:       string;
      latency_ms:   number;
    }>("/api/chat/", { message, history }),

  /** Available tools + intent routing table */
  capabilities: () =>
    get<{
      tools:          Array<{ name: string; description: string; parameters: string[] }>;
      intent_routing: Record<string, string[]>;
      model:          string;
      max_history:    number;
    }>("/api/chat/capabilities"),

  /** Personalised suggested questions */
  suggestedQuestions: () =>
    get<{ questions: string[] }>("/api/chat/suggested-questions"),
};
