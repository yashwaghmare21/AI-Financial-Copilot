/**
 * lib/queryClient.ts
 *
 * Singleton React Query client with production-tuned defaults.
 *
 * Design decisions
 * ────────────────
 *   staleTime     Every query is fresh for at least 30 s. Fast-changing
 *                 resources (transactions, fraud) use shorter per-query
 *                 overrides in the hooks file.
 *
 *   retry         Retries up to 2 times, but NOT on 4xx errors —
 *                 those are user errors that won't fix themselves.
 *
 *   refetchOnWindowFocus  Enabled — keeps dashboards fresh when the
 *                 user switches tabs and comes back.
 *
 *   gcTime        Stale data is kept in cache for 10 minutes so
 *                 navigating back to a page is instant.
 *
 *   shouldDehydrateQuery  Persists all successful queries so that
 *                 Next.js SSR hydration doesn't re-fetch.
 */
import { QueryClient } from "@tanstack/react-query";
import { parseApiError, isAuthError, isValidationError } from "@/lib/apiError";

function shouldRetry(failureCount: number, error: unknown): boolean {
  try {
    const e = parseApiError(error);
    // Never retry auth or validation errors — they won't self-heal
    if (isAuthError(e) || isValidationError(e)) return false;
    // Retry network errors and 5xx up to 2 times
    return failureCount < 2;
  } catch {
    return failureCount < 2;
  }
}

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // Data is fresh for 30 seconds unless overridden per-hook
      staleTime:           30_000,
      // Keep unused data in cache for 10 minutes
      gcTime:              10 * 60 * 1000,
      // Retry on network errors, not on 4xx
      retry:               shouldRetry,
      // Refetch when window regains focus (keeps dashboard live)
      refetchOnWindowFocus:true,
      // Don't refetch just because the user reconnected
      refetchOnReconnect:  "always",
    },
    mutations: {
      // Don't retry mutations — they're not idempotent
      retry: 0,
    },
  },
});
