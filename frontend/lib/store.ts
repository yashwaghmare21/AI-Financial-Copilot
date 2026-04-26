/**
 * lib/store.ts — Zustand global UI state store.
 */
import { create } from "zustand";
import { persist } from "zustand/middleware";

interface DateRange {
  from: string | null;
  to:   string | null;
}

interface AppStore {
  // Date range filter (shared across analytics pages)
  dateRange:    DateRange;
  setDateRange: (range: DateRange) => void;
  clearDateRange: () => void;

  // Sidebar
  sidebarCollapsed: boolean;
  setSidebarCollapsed: (v: boolean) => void;
  toggleSidebar: () => void;

  // Active currency
  currency: string;
  setCurrency: (c: string) => void;

  // Prediction horizon
  predictionHorizon: number;
  setPredictionHorizon: (h: number) => void;

  // Fraud min risk filter
  fraudMinRisk: string;
  setFraudMinRisk: (r: string) => void;

  // Unread insight count badge
  unreadInsights: number;
  setUnreadInsights: (n: number) => void;
  decrementUnread: () => void;
}

export const useStore = create<AppStore>()(
  persist(
    (set) => ({
      dateRange:    { from: null, to: null },
      setDateRange: (range) => set({ dateRange: range }),
      clearDateRange: ()   => set({ dateRange: { from: null, to: null } }),

      sidebarCollapsed: false,
      setSidebarCollapsed: (v) => set({ sidebarCollapsed: v }),
      toggleSidebar: () => set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),

      currency: "INR",
      setCurrency: (c) => set({ currency: c }),

      predictionHorizon: 30,
      setPredictionHorizon: (h) => set({ predictionHorizon: h }),

      fraudMinRisk: "medium",
      setFraudMinRisk: (r) => set({ fraudMinRisk: r }),

      unreadInsights: 0,
      setUnreadInsights: (n) => set({ unreadInsights: n }),
      decrementUnread:  ()  => set((s) => ({ unreadInsights: Math.max(0, s.unreadInsights - 1) })),
    }),
    {
      name: "fincopilot-ui-state",
      // Only persist non-sensitive UI preferences
      partialize: (state) => ({
        sidebarCollapsed:  state.sidebarCollapsed,
        currency:          state.currency,
        predictionHorizon: state.predictionHorizon,
        fraudMinRisk:      state.fraudMinRisk,
      }),
    }
  )
);
