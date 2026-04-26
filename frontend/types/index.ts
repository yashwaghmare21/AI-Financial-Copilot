// ─────────────────────────────────────────────────────────────────────────────
// types/index.ts — Central type definitions mirroring the FastAPI schemas
// ─────────────────────────────────────────────────────────────────────────────

// ── Auth ──────────────────────────────────────────────────────────────────────
export interface User {
  id: number;
  email: string;
  username: string;
  full_name: string | null;
  monthly_income: number;
  currency: string;
  savings_goal: number;
  timezone: string;
  avatar_url: string | null;
  is_active: boolean;
  is_verified: boolean;
  is_admin: boolean;
  last_login_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface TokenPairResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  user_id: number;
  username: string;
}

export interface LoginPayload {
  email: string;
  password: string;
}

export interface SignupPayload {
  email: string;
  username: string;
  password: string;
  full_name?: string;
  monthly_income?: number;
  currency?: string;
}

// ── Transactions ──────────────────────────────────────────────────────────────
export type TransactionType = "debit" | "credit";
export type TransactionSource = "csv" | "sms" | "manual" | "api";
export type TransactionCategory =
  | "Food" | "Shopping" | "Travel" | "Bills"
  | "Entertainment" | "Subscriptions" | "Health"
  | "Education" | "Transfers" | "Other";

export interface Transaction {
  id: number;
  user_id: number;
  date: string;
  description: string;
  merchant: string | null;
  amount: number;
  currency: string;
  transaction_type: TransactionType;
  category: TransactionCategory;
  sub_category: string | null;
  ai_confidence: number;
  classification_method: string;
  is_subscription: boolean;
  fraud_score: number;
  fraud_flags: string | null;
  is_flagged: boolean;
  source: TransactionSource;
  reference_id: string | null;
  notes: string | null;
  tags: string | null;
  balance_after: number | null;
  subscription_id: number | null;
  created_at: string;
  updated_at: string;
}

export interface TransactionPage {
  items: Transaction[];
  total: number;
  page: number;
  page_size: number;
  has_next: boolean;
}

export interface TransactionFilters {
  page?: number;
  page_size?: number;
  category?: TransactionCategory;
  transaction_type?: TransactionType;
  merchant?: string;
  flagged?: boolean;
  date_from?: string;
  date_to?: string;
  sort_by?: "date" | "amount" | "created_at";
  sort_dir?: "asc" | "desc";
}

export interface UploadResult {
  filename: string;
  bank_detected: string;
  file_size_bytes: number;
  total_rows: number;
  parsed_rows: number;
  inserted: number;
  duplicates_csv: number;
  duplicates_db: number;
  skipped: number;
  total_debit: number;
  total_credit: number;
  currency: string;
  date_range: [string, string] | null;
  auto_classified: number;
  manual_classified: number;
  avg_confidence: number;
  flagged_count: number;
  processing_ms: number;
  parse_errors: Array<{ row: number; reason: string }>;
}

// ── Analytics ─────────────────────────────────────────────────────────────────
export interface CategoryBreakdown {
  category: string;
  total: number;
  count: number;
  avg: number;
  min: number;
  max: number;
  percentage: number;
}

export interface MonthlyData {
  month: string;
  label: string;
  total_spent: number;
  total_income: number;
  net: number;
  debit_count: number;
  credit_count: number;
  avg_debit: number;
  savings_rate: number;
  category_split: Record<string, number>;
}

export interface MerchantStat {
  merchant: string;
  total: number;
  transaction_count: number;
  avg_amount: number;
  first_seen: string;
  last_seen: string;
  categories: string[];
}

export interface AnalyticsSummary {
  summary: {
    total_spent: number;
    total_income: number;
    net_balance: number;
    transaction_count: number;
    avg_transaction: number;
    avg_daily_spend: number;
    top_category: string;
    savings_rate_pct: number;
  };
  categories: Record<string, CategoryBreakdown>;
  monthly: MonthlyData[];
  weekly: WeeklyData[];
  merchants: MerchantStat[];
  daily: Record<string, number>;
  patterns: PatternData;
  charts: ChartPayloads;
  comparison: ComparisonData | null;
  currency: string;
  date_range: { from: string | null; to: string | null };
  generated_at: string;
}

export interface WeeklyData {
  week_key: string;
  week_start: string;
  total_spent: number;
  total_income: number;
  debit_count: number;
}

export interface PatternData {
  day_of_week: Record<string, number>;
  hour_of_day: Record<string, number>;
  streak: { current_streak_days: number; longest_streak_days: number; last_spend_date: string };
}

export interface ComparisonData {
  current_label: string;
  previous_label: string;
  total_spent: PeriodDelta;
  total_income: PeriodDelta;
  net_balance: PeriodDelta;
  avg_transaction: PeriodDelta;
  category_deltas: Record<string, PeriodDelta>;
  new_categories: string[];
  dropped_categories: string[];
  merchant_deltas: Record<string, PeriodDelta>;
}

export interface PeriodDelta {
  current: number;
  previous: number;
  delta: number;
  pct_change: number;
  direction: "up" | "down" | "flat";
  is_improvement: boolean;
}

// Chart payloads are pass-through to Recharts
export type ChartPayloads = Record<string, unknown>;

// ── Health Score ──────────────────────────────────────────────────────────────
export interface DimensionResult {
  key: string;
  name: string;
  raw_score: number;
  max_score: number;
  ratio: number;
  grade: string;
  status: "excellent" | "good" | "fair" | "poor" | "critical";
  value: number;
  value_label: string;
  signals: string[];
  benchmark: number | null;
}

export interface ImprovementAction {
  priority: number;
  dimension: string;
  title: string;
  description: string;
  potential_gain: number;
  effort: "quick" | "medium" | "long-term";
  icon: string;
}

export interface MonthlyHealthSnapshot {
  month: string;
  label: string;
  score: number;
  grade: string;
  total_spent: number;
  total_income: number;
  savings_rate: number;
}

export interface HealthReport {
  score: number;
  grade: string;
  status: string;
  percentile: number;
  dimensions: DimensionResult[];
  strongest: string;
  weakest: string;
  total_spent: number;
  total_income: number;
  net_balance: number;
  savings_amount: number;
  avg_monthly_spend: number;
  effective_income: number;
  improvement_actions: ImprovementAction[];
  monthly_trend: MonthlyHealthSnapshot[];
  charts: ChartPayloads;
  computed_at: string;
  data_quality: "high" | "medium" | "low";
  months_of_data: number;
  transaction_count: number;
}

// ── Subscriptions ─────────────────────────────────────────────────────────────
export interface Subscription {
  id: number;
  user_id: number;
  merchant: string;
  display_name: string | null;
  amount: number;
  currency: string;
  billing_cycle: "weekly" | "biweekly" | "monthly" | "quarterly" | "annual" | "irregular";
  monthly_equivalent: number;
  category: string;
  detection_method: "automatic" | "manual";
  detection_confidence: number;
  occurrence_count: number;
  first_seen_at: string | null;
  last_charged_at: string | null;
  next_billing_date: string | null;
  is_active: boolean;
  is_confirmed: boolean;
  is_cancelled: boolean;
  cancelled_at: string | null;
  logo_url: string | null;
  website_url: string | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface DetectedSubscription {
  merchant: string;
  display_name: string;
  cycle: string;
  avg_amount: number;
  monthly_equivalent: number;
  occurrence_count: number;
  confidence: number;
  next_billing_date: string | null;
  days_until_charge: number | null;
  churn: {
    is_churned: boolean;
    days_overdue: number;
    confidence: number;
    expected_charge: string;
  };
  category: string;
  logo_emoji: string | null;
  is_known_service: boolean;
}

export interface SubscriptionPortfolio {
  total_monthly_cost: number;
  total_annual_cost: number;
  pct_of_income: number;
  income_burden_level: "low" | "moderate" | "high" | "critical";
  category_breakdown: Record<string, { count: number; monthly_cost: number; pct: number }>;
  upcoming_charges: UpcomingCharge[];
  upcoming_total: number;
  alerts: CostAlert[];
  optimisation_tips: OptimisationTip[];
  charts: ChartPayloads;
}

export interface UpcomingCharge {
  merchant: string;
  amount: number;
  currency: string;
  days_until: number;
  charge_date: string;
  category: string;
  logo_emoji: string | null;
}

export interface CostAlert {
  alert_type: string;
  severity: "info" | "warning" | "critical";
  title: string;
  message: string;
  merchant: string | null;
  amount: number | null;
}

export interface OptimisationTip {
  tip_type: string;
  merchant: string;
  title: string;
  message: string;
  saving_per_month: number;
}

// ── Predictions ───────────────────────────────────────────────────────────────
export interface BalancePredictionPoint {
  date: string;
  predicted_balance: number;
  lower_bound: number;
  upper_bound: number;
}

export interface SpendingForecastPoint {
  date: string;
  predicted: number;
  lower_bound: number;
  upper_bound: number;
}

export interface ForecastResult {
  model_used: string;
  model_version: string;
  horizon_days: number;
  confidence_interval: number;
  currency: string;
  training_stats: {
    n_records: number;
    n_days: number;
    data_quality: "high" | "medium" | "low";
    avg_daily_spend: number;
    current_balance: number;
  };
  balance_forecast: {
    model_type: string;
    last_known_value: number;
    last_known_date: string;
    predicted_end: number;
    min_predicted: number;
    max_predicted: number;
    trend_direction: "increasing" | "decreasing" | "stable";
    trend_slope: number;
    points: BalancePredictionPoint[];
  };
  spending_forecast: {
    avg_daily_forecast: number;
    total_forecast_spend: number;
    trend_direction: string;
    high_spend_days: string[];
    weekly_pattern: Record<string, number>;
    points: SpendingForecastPoint[];
  };
  anomalies: SpendingAnomaly[];
  risk_days: RiskDay[];
  charts: ChartPayloads;
  computed_at: string;
  warnings: string[];
}

export interface SpendingAnomaly {
  date: string;
  actual: number;
  expected: number;
  deviation: number;
  z_score: number;
  severity: "mild" | "moderate" | "severe";
  direction: "spike" | "drop";
  description: string;
}

export interface RiskDay {
  date: string;
  predicted: number;
  predicted_upper: number;
  risk_level: "elevated" | "high";
  reason: string;
}

// ── Insights ──────────────────────────────────────────────────────────────────
export interface InsightCard {
  insight_type: "warning" | "positive" | "tip" | "neutral" | "alert" | "prediction" | "milestone";
  severity: "low" | "medium" | "high";
  source_module: string;
  priority: number;
  title: string;
  message: string;
  icon: string;
  action_label: string | null;
  action_url: string | null;
  metric_key: string | null;
  metric_value: number | null;
  metric_unit: string | null;
}

export interface InsightBatch {
  insights: InsightCard[];
  total: number;
  by_type: Record<string, number>;
  by_severity: Record<string, number>;
  profile: {
    persona: "saver" | "balanced" | "lifestyle" | "impulsive";
    savings_rate: number;
    top_category: string | null;
    is_over_budget: boolean;
    avg_monthly_spend: number;
    months_of_data: number;
    subscription_pct: number;
  };
  data_window: string;
  generated_at: string;
}

// ── Fraud ─────────────────────────────────────────────────────────────────────
export interface FraudResult {
  transaction_id: number | null;
  date: string;
  amount: number;
  merchant: string | null;
  composite_score: number;
  rule_score: number;
  ml_score: number;
  ml_available: boolean;
  risk_level: "none" | "low" | "medium" | "high" | "critical";
  is_flagged: boolean;
  confidence: number;
  triggered_signals: string[];
  primary_reason: string;
  all_evidence: string[];
}

export interface FraudPortfolio {
  total_scored: number;
  flagged_count: number;
  critical_count: number;
  high_count: number;
  medium_count: number;
  low_count: number;
  flagged_amount: number;
  risk_summary: string;
  recommendations: string[];
  top_flagged: FraudResult[];
  charts: ChartPayloads;
}

// ── Classification ────────────────────────────────────────────────────────────
export interface ClassifyResponse {
  category: TransactionCategory;
  confidence: number;
  method: string;
  ml_available: boolean;
  alternatives: Array<{ category: string; confidence: number }>;
}

// ── Generic ───────────────────────────────────────────────────────────────────
export interface MessageResponse {
  message: string;
}

export interface ApiError {
  detail: string | Record<string, unknown>;
  status: number;
}

// ── UI State ──────────────────────────────────────────────────────────────────
export type ToastVariant = "success" | "error" | "warning" | "info";

export interface DateRange {
  from: Date | null;
  to: Date | null;
}

export type SortDirection = "asc" | "desc";

export interface PaginationState {
  page: number;
  page_size: number;
  total: number;
}
