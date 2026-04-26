/**
 * hooks/useAnalytics.ts — Data-fetching hooks with React Query.
 */
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  analyticsApi, healthApi, insightApi, fraudApi,
  subscriptionApi, predictionApi, transactionApi,
} from "@/lib/api";

// ── Analytics ─────────────────────────────────────────────────────────────────
export function useAnalyticsSummary(params?: { date_from?: string; date_to?: string }) {
  return useQuery({
    queryKey: ["analytics", "summary", params],
    queryFn:  () => analyticsApi.summary(params ?? {}),
    staleTime: 5 * 60 * 1000,   // 5 min
  });
}

export function useAnalyticsKpi(params?: { date_from?: string; date_to?: string }) {
  return useQuery({
    queryKey: ["analytics", "kpi", params],
    queryFn:  () => analyticsApi.kpi(params ?? {}),
    staleTime: 2 * 60 * 1000,
  });
}

export function useAnalyticsCharts(params?: { date_from?: string; date_to?: string }) {
  return useQuery({
    queryKey: ["analytics", "charts", params],
    queryFn:  () => analyticsApi.charts(params ?? {}),
    staleTime: 5 * 60 * 1000,
  });
}

// ── Transactions ──────────────────────────────────────────────────────────────
export function useTransactions(params?: Record<string, unknown>) {
  return useQuery({
    queryKey: ["transactions", params],
    queryFn:  () => transactionApi.list(params),
    staleTime: 60 * 1000,
  });
}

// ── Health ────────────────────────────────────────────────────────────────────
export function useHealthScore() {
  return useQuery({
    queryKey: ["health", "score"],
    queryFn:  () => healthApi.score(),
    staleTime: 10 * 60 * 1000,
  });
}

export function useHealthSummary() {
  return useQuery({
    queryKey: ["health", "summary"],
    queryFn:  () => healthApi.summary(),
    staleTime: 10 * 60 * 1000,
  });
}

// ── Subscriptions ─────────────────────────────────────────────────────────────
export function useSubscriptionPortfolio() {
  return useQuery({
    queryKey: ["subscriptions", "portfolio"],
    queryFn:  () => subscriptionApi.portfolio(),
    staleTime: 5 * 60 * 1000,
  });
}

export function useDetectedSubscriptions(minConfidence = 0.55) {
  return useQuery({
    queryKey: ["subscriptions", "detected", minConfidence],
    queryFn:  () => subscriptionApi.detect(minConfidence),
    staleTime: 10 * 60 * 1000,
  });
}

export function useSyncSubscriptions() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => subscriptionApi.sync(),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["subscriptions"] });
    },
  });
}

// ── Predictions ───────────────────────────────────────────────────────────────
export function usePredictions(horizon = 30) {
  return useQuery({
    queryKey: ["predictions", "latest", horizon],
    queryFn:  () => predictionApi.latest(horizon),
    staleTime: 6 * 60 * 60 * 1000,  // 6 hours (matches backend cache TTL)
  });
}

export function useRunPrediction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (horizon: number) => predictionApi.run(horizon),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["predictions"] });
    },
  });
}

// ── Insights ──────────────────────────────────────────────────────────────────
export function useInsights(max = 12) {
  return useQuery({
    queryKey: ["insights", "generate", max],
    queryFn:  () => insightApi.generate(max, false),
    staleTime: 5 * 60 * 1000,
  });
}

export function useInsightFeed(params?: Record<string, unknown>) {
  return useQuery({
    queryKey: ["insights", "feed", params],
    queryFn:  () => insightApi.feed(params),
    staleTime: 2 * 60 * 1000,
  });
}

export function usePersistInsights() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (max: number) => insightApi.persist(max),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["insights", "feed"] }),
  });
}

// ── Fraud ─────────────────────────────────────────────────────────────────────
export function useFraudScan(minRisk = "medium") {
  return useQuery({
    queryKey: ["fraud", "scan", minRisk],
    queryFn:  () => fraudApi.scan(minRisk),
    staleTime: 5 * 60 * 1000,
  });
}

export function useFraudSummary() {
  return useQuery({
    queryKey: ["fraud", "summary"],
    queryFn:  () => fraudApi.summary(),
    staleTime: 5 * 60 * 1000,
  });
}

export function useScanAll() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => fraudApi.scanAll(),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["fraud"] }),
  });
}

// ── Upload ────────────────────────────────────────────────────────────────────
export function useUploadCsv() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => transactionApi.upload(file),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["transactions"] });
      qc.invalidateQueries({ queryKey: ["analytics"] });
    },
  });
}
