/**
 * hooks/useApi.ts — Complete React Query hooks for every API endpoint.
 *
 * Naming conventions
 * ──────────────────
 *   useXxx()         → useQuery (read, cached)
 *   useXxxMutation() → useMutation (write, not cached)
 *   QUERY_KEYS       → stable object used for targeted invalidation
 *
 * Cache invalidation strategy
 * ───────────────────────────
 *   Mutations invalidate exactly the keys their writes affect:
 *     createTransaction  → ["transactions"], ["analytics"]
 *     uploadCsv          → ["transactions"], ["analytics"], ["fraud"]
 *     syncSubscriptions  → ["subscriptions"]
 *     scanAll            → ["fraud"]
 *   This avoids the "nuke everything" anti-pattern.
 *
 * Optimistic updates
 * ──────────────────
 *   updateTransaction: immediately mutates the cached transaction list;
 *   rolls back on error.
 *   deleteTransaction: immediately removes the item from the list;
 *   rolls back on error.
 */
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type UseQueryOptions,
} from "@tanstack/react-query";
import {
  authApi,
  transactionApi,
  analyticsApi,
  healthApi,
  subscriptionApi,
  predictionApi,
  insightApi,
  fraudApi,
  classifyApi,
  financialInsightApi,
  chatApi,
} from "@/lib/api";
import { parseApiError } from "@/lib/apiError";
import toast from "react-hot-toast";
import type {
  Transaction, TransactionPage, TransactionFilters,
  AnalyticsSummary, HealthReport,
  InsightBatch, InsightCard,
  ForecastResult,
  FraudPortfolio, FraudResult,
  User,
} from "@/types";
import type { UploadOptions } from "@/lib/apiClient";

// ─────────────────────────────────────────────────────────────────────────────
// Query key registry  (single source of truth for cache keys)
// ─────────────────────────────────────────────────────────────────────────────

export const QUERY_KEYS = {
  // Auth
  me:                 ["auth", "me"]                        as const,

  // Transactions
  transactions:       (f?: TransactionFilters) => ["transactions", f],
  transaction:        (id: number)             => ["transactions", id],
  transactionStats:   ["transactions", "stats"]             as const,

  // Analytics
  analytics:          (p?: Record<string, unknown>) => ["analytics", "summary", p],
  analyticsKpi:       (p?: Record<string, unknown>) => ["analytics", "kpi", p],
  analyticsCategories:(p?: Record<string, unknown>) => ["analytics", "categories", p],
  analyticsMonthly:   (p?: Record<string, unknown>) => ["analytics", "monthly", p],
  analyticsMerchants: (p?: Record<string, unknown>) => ["analytics", "merchants", p],
  analyticsCharts:    (p?: Record<string, unknown>) => ["analytics", "charts", p],
  analyticsPatterns:  (p?: Record<string, unknown>) => ["analytics", "patterns", p],
  analyticsComparison:(p?: Record<string, unknown>) => ["analytics", "comparison", p],

  // Health
  healthScore:        ["health", "score"]                   as const,
  healthSummary:      ["health", "summary"]                 as const,
  healthDimensions:   ["health", "dimensions"]              as const,
  healthRoadmap:      ["health", "roadmap"]                 as const,
  healthTrend:        ["health", "trend"]                   as const,

  // Subscriptions
  subscriptions:      (activeOnly?: boolean) => ["subscriptions", "list", activeOnly],
  subscriptionPortfolio: ["subscriptions", "portfolio"]     as const,
  subscriptionDetect: (conf?: number) => ["subscriptions", "detect", conf],
  subscriptionSummary:["subscriptions", "summary"]          as const,

  // Predictions
  predictions:        (horizon?: number) => ["predictions", "latest", horizon],
  predictionRisk:     (horizon?: number) => ["predictions", "risk", horizon],
  predictionAnomalies:["predictions", "anomalies"]          as const,

  // Insights
  insights:           (max?: number) => ["insights", "generate", max],
  insightFeed:        (p?: Record<string, unknown>) => ["insights", "feed", p],
  insightProfile:     ["insights", "profile"]               as const,
  insightSavings:     ["insights", "savings"]               as const,
  insightUnread:      ["insights", "unread"]                as const,

  // Fraud
  fraudScan:          (minRisk?: string) => ["fraud", "scan", minRisk],
  fraudFlagged:       (risk?: string) => ["fraud", "flagged", risk],
  fraudSummary:       ["fraud", "summary"]                  as const,
  fraudTransaction:   (id: number) => ["fraud", "transaction", id],

  // Chat
  chatSuggestions:    ["chat", "suggestions"]               as const,
  chatCapabilities:   ["chat", "capabilities"]              as const,
} as const;

// ─────────────────────────────────────────────────────────────────────────────
// Auth
// ─────────────────────────────────────────────────────────────────────────────

export function useMe() {
  return useQuery({
    queryKey:  QUERY_KEYS.me,
    queryFn:   () => authApi.me() as Promise<User>,
    staleTime: 60 * 1000,
  });
}

export function useUpdateMeMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: authApi.update,
    onSuccess: (updated) => {
      qc.setQueryData(QUERY_KEYS.me, updated);
      toast.success("Profile saved");
    },
    onError: (raw) => {
      toast.error(parseApiError(raw).message);
    },
  });
}

export function useChangePasswordMutation() {
  return useMutation({
    mutationFn: authApi.changePassword,
    onSuccess: () => toast.success("Password changed"),
    onError:   (raw) => toast.error(parseApiError(raw).message),
  });
}

// ─────────────────────────────────────────────────────────────────────────────
// Transactions
// ─────────────────────────────────────────────────────────────────────────────

export function useTransactions(filters?: TransactionFilters) {
  return useQuery({
    queryKey:  QUERY_KEYS.transactions(filters),
    queryFn:   () => transactionApi.list(filters) as Promise<TransactionPage>,
    staleTime: 60 * 1000,
  });
}

export function useTransaction(id: number, options?: Partial<UseQueryOptions<Transaction>>) {
  return useQuery({
    queryKey: QUERY_KEYS.transaction(id),
    queryFn:  () => transactionApi.get(id) as Promise<Transaction>,
    ...options,
  });
}

export function useTransactionStats() {
  return useQuery({
    queryKey:  QUERY_KEYS.transactionStats,
    queryFn:   transactionApi.stats,
    staleTime: 2 * 60 * 1000,
  });
}

export function useCreateTransactionMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: transactionApi.create,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["transactions"] });
      qc.invalidateQueries({ queryKey: ["analytics"] });
      toast.success("Transaction added");
    },
    onError: (raw) => toast.error(parseApiError(raw).message),
  });
}

export function useUpdateTransactionMutation() {
  const qc = useQueryClient();
  return useMutation<
    Transaction,
    unknown,
    { id: number; data: Partial<Transaction> }
  >({
    mutationFn: ({ id, data }) => transactionApi.update(id, data) as Promise<Transaction>,

    // Optimistic update — immediately reflect the change in the list
    onMutate: async ({ id, data }) => {
      await qc.cancelQueries({ queryKey: ["transactions"] });
      const previous = qc.getQueriesData<TransactionPage>({ queryKey: ["transactions"] });

      qc.setQueriesData<TransactionPage>({ queryKey: ["transactions"] }, (page) => {
        if (!page) return page;
        return {
          ...page,
          items: page.items.map((t) => (t.id === id ? { ...t, ...data } : t)),
        };
      });

      // Also update the single-transaction cache
      qc.setQueryData<Transaction>(QUERY_KEYS.transaction(id), (old) =>
        old ? { ...old, ...data } : old
      );

      return { previous };
    },

    onError: (raw, _vars, ctx: any) => {
      // Roll back optimistic update
      if (ctx?.previous) {
        ctx.previous.forEach(([key, data]: [unknown[], TransactionPage]) => {
          qc.setQueryData(key, data);
        });
      }
      toast.error(parseApiError(raw).message);
    },

    onSettled: (_, __, { id }) => {
      qc.invalidateQueries({ queryKey: QUERY_KEYS.transaction(id) });
    },
  });
}

export function useDeleteTransactionMutation() {
  const qc = useQueryClient();
  return useMutation<void, unknown, number>({
    mutationFn: transactionApi.delete,

    onMutate: async (id) => {
      await qc.cancelQueries({ queryKey: ["transactions"] });
      const previous = qc.getQueriesData<TransactionPage>({ queryKey: ["transactions"] });

      qc.setQueriesData<TransactionPage>({ queryKey: ["transactions"] }, (page) => {
        if (!page) return page;
        return {
          ...page,
          items: page.items.filter((t) => t.id !== id),
          total: page.total - 1,
        };
      });

      return { previous };
    },

    onError: (raw, _id, ctx: any) => {
      if (ctx?.previous) {
        ctx.previous.forEach(([key, data]: [unknown[], TransactionPage]) => {
          qc.setQueryData(key, data);
        });
      }
      toast.error(parseApiError(raw).message);
    },

    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["analytics"] });
      toast.success("Transaction deleted");
    },
  });
}

export function useUploadCsvMutation() {
  const qc = useQueryClient();
  return useMutation<
    unknown,
    unknown,
    { file: File; options?: UploadOptions }
  >({
    mutationFn: ({ file, options }) => transactionApi.upload(file, options),
    onSuccess: (result: any) => {
      qc.invalidateQueries({ queryKey: ["transactions"] });
      qc.invalidateQueries({ queryKey: ["analytics"] });
      qc.invalidateQueries({ queryKey: ["fraud"] });
      qc.invalidateQueries({ queryKey: ["insights"] });
      toast.success(
        `Imported ${result?.inserted ?? "?"} transactions from ${result?.bank_detected ?? "CSV"}`
      );
    },
    onError: (raw) => toast.error(parseApiError(raw).message),
  });
}

// ─────────────────────────────────────────────────────────────────────────────
// Analytics
// ─────────────────────────────────────────────────────────────────────────────

type DateParams = { date_from?: string; date_to?: string };

export function useAnalyticsSummary(params?: DateParams & { include_charts?: boolean }) {
  return useQuery({
    queryKey:  QUERY_KEYS.analytics(params),
    queryFn:   () => analyticsApi.summary(params) as Promise<AnalyticsSummary>,
    staleTime: 5 * 60 * 1000,
  });
}

export function useAnalyticsKpi(params?: DateParams) {
  return useQuery({
    queryKey:  QUERY_KEYS.analyticsKpi(params),
    queryFn:   () => analyticsApi.kpi(params),
    staleTime: 2 * 60 * 1000,
  });
}

export function useAnalyticsCategories(params?: DateParams) {
  return useQuery({
    queryKey:  QUERY_KEYS.analyticsCategories(params),
    queryFn:   () => analyticsApi.categories(params),
    staleTime: 5 * 60 * 1000,
  });
}

export function useAnalyticsMonthly(params?: DateParams) {
  return useQuery({
    queryKey:  QUERY_KEYS.analyticsMonthly(params),
    queryFn:   () => analyticsApi.monthly(params),
    staleTime: 5 * 60 * 1000,
  });
}

export function useAnalyticsMerchants(params?: DateParams & { top_n?: number }) {
  return useQuery({
    queryKey:  QUERY_KEYS.analyticsMerchants(params),
    queryFn:   () => analyticsApi.merchants(params),
    staleTime: 10 * 60 * 1000,
  });
}

export function useAnalyticsCharts(params?: DateParams) {
  return useQuery({
    queryKey:  QUERY_KEYS.analyticsCharts(params),
    queryFn:   () => analyticsApi.charts(params),
    staleTime: 5 * 60 * 1000,
  });
}

export function useAnalyticsComparison(params?: DateParams) {
  return useQuery({
    queryKey:  QUERY_KEYS.analyticsComparison(params),
    queryFn:   () => analyticsApi.comparison(params),
    staleTime: 10 * 60 * 1000,
  });
}

// ─────────────────────────────────────────────────────────────────────────────
// Health
// ─────────────────────────────────────────────────────────────────────────────

export function useHealthScore() {
  return useQuery({
    queryKey:  QUERY_KEYS.healthScore,
    queryFn:   () => healthApi.score() as Promise<HealthReport>,
    staleTime: 15 * 60 * 1000,
  });
}

export function useHealthSummary() {
  return useQuery({
    queryKey:  QUERY_KEYS.healthSummary,
    queryFn:   healthApi.summary,
    staleTime: 10 * 60 * 1000,
  });
}

export function useHealthRoadmap() {
  return useQuery({
    queryKey:  QUERY_KEYS.healthRoadmap,
    queryFn:   healthApi.roadmap,
    staleTime: 15 * 60 * 1000,
  });
}

export function useHealthTrend() {
  return useQuery({
    queryKey:  QUERY_KEYS.healthTrend,
    queryFn:   healthApi.trend,
    staleTime: 30 * 60 * 1000,
  });
}

// ─────────────────────────────────────────────────────────────────────────────
// Subscriptions
// ─────────────────────────────────────────────────────────────────────────────

export function useSubscriptions(activeOnly = true) {
  return useQuery({
    queryKey:  QUERY_KEYS.subscriptions(activeOnly),
    queryFn:   () => subscriptionApi.list(activeOnly),
    staleTime: 5 * 60 * 1000,
  });
}

export function useSubscriptionPortfolio() {
  return useQuery({
    queryKey:  QUERY_KEYS.subscriptionPortfolio,
    queryFn:   subscriptionApi.portfolio,
    staleTime: 5 * 60 * 1000,
  });
}

export function useDetectedSubscriptions(minConfidence = 0.55) {
  return useQuery({
    queryKey:  QUERY_KEYS.subscriptionDetect(minConfidence),
    queryFn:   () => subscriptionApi.detect(minConfidence),
    staleTime: 10 * 60 * 1000,
  });
}

export function useSyncSubscriptionsMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: subscriptionApi.sync,
    onSuccess: (result: any) => {
      qc.invalidateQueries({ queryKey: ["subscriptions"] });
      toast.success(`Synced: ${result?.created ?? 0} new, ${result?.updated ?? 0} updated`);
    },
    onError: (raw) => toast.error(parseApiError(raw).message),
  });
}

export function useCancelSubscriptionMutation() {
  const qc = useQueryClient();
  return useMutation<unknown, unknown, number>({
    mutationFn: subscriptionApi.cancel,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["subscriptions"] });
      toast.success("Subscription cancelled");
    },
    onError: (raw) => toast.error(parseApiError(raw).message),
  });
}

// ─────────────────────────────────────────────────────────────────────────────
// Predictions
// ─────────────────────────────────────────────────────────────────────────────

export function usePredictions(horizon = 30) {
  return useQuery({
    queryKey:  QUERY_KEYS.predictions(horizon),
    queryFn:   () => predictionApi.latest(horizon) as Promise<ForecastResult>,
    staleTime: 6 * 60 * 60 * 1000,   // 6 h — matches backend cache TTL
  });
}

export function useRunPredictionMutation() {
  const qc = useQueryClient();
  return useMutation<ForecastResult, unknown, number>({
    mutationFn: (horizon) => predictionApi.run(horizon) as Promise<ForecastResult>,
    onSuccess: (result) => {
      qc.setQueryData(QUERY_KEYS.predictions(result.horizon_days), result);
      toast.success("Fresh forecast generated");
    },
    onError: (raw) => toast.error(parseApiError(raw).message),
  });
}

export function usePredictionRiskDays(horizon = 30) {
  return useQuery({
    queryKey:  QUERY_KEYS.predictionRisk(horizon),
    queryFn:   () => predictionApi.riskDays(horizon),
    staleTime: 6 * 60 * 60 * 1000,
  });
}

export function usePredictionAnomalies(thresholdZ = 2.0) {
  return useQuery({
    queryKey:  QUERY_KEYS.predictionAnomalies,
    queryFn:   () => predictionApi.anomalies(thresholdZ),
    staleTime: 30 * 60 * 1000,
  });
}

// ─────────────────────────────────────────────────────────────────────────────
// Insights
// ─────────────────────────────────────────────────────────────────────────────

export function useInsights(maxInsights = 12, withForecast = false) {
  return useQuery({
    queryKey:  QUERY_KEYS.insights(maxInsights),
    queryFn:   () => insightApi.generate(maxInsights, withForecast) as Promise<InsightBatch>,
    staleTime: 5 * 60 * 1000,
  });
}

export function useInsightFeed(params?: {
  page?:         number;
  page_size?:    number;
  insight_type?: string;
  unread_only?:  boolean;
}) {
  return useQuery({
    queryKey:  QUERY_KEYS.insightFeed(params),
    queryFn:   () => insightApi.feed(params),
    staleTime: 2 * 60 * 1000,
  });
}

export function useInsightProfile() {
  return useQuery({
    queryKey:  QUERY_KEYS.insightProfile,
    queryFn:   insightApi.profile,
    staleTime: 10 * 60 * 1000,
  });
}

export function useInsightSavings() {
  return useQuery({
    queryKey:  QUERY_KEYS.insightSavings,
    queryFn:   insightApi.savings,
    staleTime: 10 * 60 * 1000,
  });
}

export function usePersistInsightsMutation() {
  const qc = useQueryClient();
  return useMutation<unknown, unknown, number>({
    mutationFn: insightApi.persist,
    onSuccess:  () => qc.invalidateQueries({ queryKey: ["insights", "feed"] }),
    onError:    (raw) => toast.error(parseApiError(raw).message),
  });
}

export function useInsightUnreadCount() {
  return useQuery({
    queryKey:  QUERY_KEYS.insightUnread,
    queryFn:   financialInsightApi.unreadCount,
    staleTime: 60 * 1000,
    refetchInterval: 5 * 60 * 1000,   // poll every 5 min for badge
  });
}

export function useMarkInsightsReadMutation() {
  const qc = useQueryClient();
  return useMutation<unknown, unknown, number[]>({
    mutationFn: financialInsightApi.markRead,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["insights", "feed"] });
      qc.invalidateQueries({ queryKey: QUERY_KEYS.insightUnread });
    },
  });
}

// ─────────────────────────────────────────────────────────────────────────────
// Fraud
// ─────────────────────────────────────────────────────────────────────────────

export function useFraudScan(
  minRisk: "none" | "low" | "medium" | "high" | "critical" = "medium"
) {
  return useQuery({
    queryKey:  QUERY_KEYS.fraudScan(minRisk),
    queryFn:   () => fraudApi.scan(minRisk),
    staleTime: 5 * 60 * 1000,
  });
}

export function useFraudFlagged(
  riskLevel: "medium" | "high" | "critical" = "medium"
) {
  return useQuery({
    queryKey:  QUERY_KEYS.fraudFlagged(riskLevel),
    queryFn:   () => fraudApi.flagged(riskLevel),
    staleTime: 5 * 60 * 1000,
  });
}

export function useFraudSummary() {
  return useQuery({
    queryKey:  QUERY_KEYS.fraudSummary,
    queryFn:   fraudApi.summary,
    staleTime: 5 * 60 * 1000,
  });
}

export function useFraudTransaction(id: number) {
  return useQuery({
    queryKey: QUERY_KEYS.fraudTransaction(id),
    queryFn:  () => fraudApi.transaction(id),
  });
}

export function useScanAllMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fraudApi.scanAll,
    onSuccess: (res: any) => {
      qc.invalidateQueries({ queryKey: ["fraud"] });
      toast.success(res?.message ?? "Full scan complete");
    },
    onError: (raw) => toast.error(parseApiError(raw).message),
  });
}

export function useRescanTransactionMutation() {
  const qc = useQueryClient();
  return useMutation<unknown, unknown, number>({
    mutationFn: fraudApi.rescan,
    onSuccess: (_r, id) => {
      qc.invalidateQueries({ queryKey: ["fraud"] });
      qc.invalidateQueries({ queryKey: QUERY_KEYS.transaction(id) });
    },
    onError: (raw) => toast.error(parseApiError(raw).message),
  });
}

// ─────────────────────────────────────────────────────────────────────────────
// Classification
// ─────────────────────────────────────────────────────────────────────────────

export function useClassifySingleMutation() {
  return useMutation({
    mutationFn: classifyApi.single,
    onError: (raw) => toast.error(parseApiError(raw).message),
  });
}

export function useClassifyFeedbackMutation() {
  return useMutation({
    mutationFn: classifyApi.feedback,
    onSuccess: () => toast.success("Thanks — feedback submitted"),
    onError: (raw) => toast.error(parseApiError(raw).message),
  });
}

// ─────────────────────────────────────────────────────────────────────────────
// Chat
// ─────────────────────────────────────────────────────────────────────────────

export function useChatSuggestions() {
  return useQuery({
    queryKey:  QUERY_KEYS.chatSuggestions,
    queryFn:   chatApi.suggestedQuestions,
    staleTime: 10 * 60 * 1000,
  });
}

export function useChatCapabilities() {
  return useQuery({
    queryKey:  QUERY_KEYS.chatCapabilities,
    queryFn:   chatApi.capabilities,
    staleTime: 60 * 60 * 1000,  // Rarely changes
  });
}

export function useSendChatMutation() {
  return useMutation({
    mutationFn: ({
      message,
      history,
    }: {
      message: string;
      history: Array<{ role: "user" | "assistant"; content: string }>;
    }) => chatApi.send(message, history),
    onError: (raw) => toast.error(parseApiError(raw).message),
  });
}
