/**
 * pages/dashboard/subscriptions.tsx
 *
 * Subscriptions overview — distinctive dark editorial aesthetic.
 * Shows detected subscriptions, monthly cost summary, upcoming charges
 * timeline, burden meter, alerts, and optimisation tips.
 */
"use client";

import React, { useEffect, useRef, useState } from "react";
import DashboardLayout from "@/components/layout/DashboardLayout";
import { subscriptionApi } from "@/lib/api";
import { fmtCurrency, fmtDate, cn } from "@/lib/utils";
import toast from "react-hot-toast";

// ─────────────────────────────────────────────────────────────────────────────
// Types
// ─────────────────────────────────────────────────────────────────────────────

interface DetectedSub {
  merchant: string;
  display_name: string;
  cycle: string;
  avg_amount: number;
  monthly_equivalent: number;
  occurrence_count: number;
  confidence: number;
  days_until_charge: number | null;
  next_billing_date: string | null;
  churn: { is_churned: boolean; days_overdue: number };
  category: string;
  logo_emoji: string | null;
  is_known_service: boolean;
  currency?: string;
}

interface Portfolio {
  total_monthly_cost: number;
  total_annual_cost: number;
  pct_of_income: number;
  income_burden_level: "low" | "moderate" | "high" | "critical";
  category_breakdown: Record<string, { count: number; monthly_cost: number; pct: number }>;
  upcoming_charges: Array<{
    merchant: string;
    amount: number;
    currency: string;
    days_until: number;
    charge_date: string;
    category: string;
    logo_emoji: string | null;
  }>;
  upcoming_total: number;
  alerts: Array<{
    alert_type: string;
    severity: string;
    title: string;
    message: string;
    merchant: string | null;
    amount: number | null;
  }>;
  optimisation_tips: Array<{
    tip_type: string;
    merchant: string;
    title: string;
    message: string;
    saving_per_month: number;
  }>;
}

// ─────────────────────────────────────────────────────────────────────────────
// Constants
// ─────────────────────────────────────────────────────────────────────────────

const CYCLE_SHORT: Record<string, string> = {
  weekly: "wk", biweekly: "2wk", monthly: "mo",
  quarterly: "qtr", annual: "yr", irregular: "?",
};

const BURDEN_CONFIG = {
  low:      { label: "Healthy",   colour: "#22c55e", track: "#14532d" },
  moderate: { label: "Moderate",  colour: "#eab308", track: "#713f12" },
  high:     { label: "High",      colour: "#f97316", track: "#7c2d12" },
  critical: { label: "Critical",  colour: "#ef4444", track: "#7f1d1d" },
};

const CAT_COLOURS: Record<string, string> = {
  Entertainment: "#a855f7",
  Subscriptions: "#06b6d4",
  Bills:         "#ef4444",
  Health:        "#22c55e",
  Education:     "#f59e0b",
  Shopping:      "#3b82f6",
  Other:         "#64748b",
};

// ─────────────────────────────────────────────────────────────────────────────
// SVG Donut Ring
// ─────────────────────────────────────────────────────────────────────────────

function RingMeter({
  value,
  max = 100,
  size = 80,
  strokeWidth = 6,
  colour,
  track,
  children,
}: {
  value: number;
  max?: number;
  size?: number;
  strokeWidth?: number;
  colour: string;
  track: string;
  children?: React.ReactNode;
}) {
  const r = (size - strokeWidth) / 2;
  const circ = 2 * Math.PI * r;
  const pct = Math.min(value / max, 1);
  const dash = circ * pct;

  return (
    <div className="relative inline-flex items-center justify-center" style={{ width: size, height: size }}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="-rotate-90">
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={track} strokeWidth={strokeWidth} />
        <circle
          cx={size / 2} cy={size / 2} r={r}
          fill="none"
          stroke={colour}
          strokeWidth={strokeWidth}
          strokeLinecap="round"
          strokeDasharray={`${dash} ${circ - dash}`}
          style={{ transition: "stroke-dasharray 1s cubic-bezier(0.16,1,0.3,1)" }}
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">{children}</div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Subscription Row
// ─────────────────────────────────────────────────────────────────────────────

function SubRow({
  sub,
  rank,
  onCancel,
  style,
}: {
  sub: DetectedSub;
  rank: number;
  onCancel?: (name: string) => void;
  style?: React.CSSProperties;
}) {
  const [expanded, setExpanded] = useState(false);
  const isChurned = sub.churn?.is_churned;
  const dueToday = sub.days_until_charge === 0;
  const overdue = sub.days_until_charge !== null && sub.days_until_charge < 0;

  return (
    <div
      className={cn(
        "group border-b border-[#1e2a3a] last:border-0 transition-colors duration-150",
        isChurned ? "opacity-40" : "hover:bg-[#131e2d]",
      )}
      style={style}
    >
      <div
        className="flex items-center gap-4 px-5 py-4 cursor-pointer"
        onClick={() => setExpanded(p => !p)}
      >
        {/* Rank */}
        <span className="font-mono text-xs text-[#3d5068] w-5 text-right shrink-0 select-none">
          {String(rank).padStart(2, "0")}
        </span>

        {/* Emoji avatar */}
        <div className="w-9 h-9 rounded-xl bg-[#1a2235] border border-[#2a3a54] flex items-center justify-center text-lg shrink-0">
          {sub.logo_emoji ?? "📦"}
        </div>

        {/* Name + meta */}
        <div className="flex-1 min-w-0">
          <div className="flex items-baseline gap-2">
            <span className="text-sm font-semibold text-slate-100 tracking-tight truncate">
              {sub.display_name || sub.merchant}
            </span>
            {sub.is_known_service && (
              <span className="text-[10px] font-mono text-[#22c55e] shrink-0">verified</span>
            )}
            {isChurned && (
              <span className="text-[10px] font-mono text-[#64748b] shrink-0">churned</span>
            )}
          </div>
          <div className="flex items-center gap-2 mt-0.5">
            <span className="text-xs text-[#3d5068] font-mono">{CYCLE_SHORT[sub.cycle] ?? sub.cycle}</span>
            <span className="text-[#1e2a3a]">·</span>
            <span className="text-xs text-[#3d5068]">{sub.occurrence_count} charges</span>
            {!isChurned && sub.days_until_charge !== null && (
              <>
                <span className="text-[#1e2a3a]">·</span>
                <span className={cn(
                  "text-xs font-medium",
                  dueToday ? "text-[#f97316]" :
                  overdue  ? "text-[#ef4444]" :
                  sub.days_until_charge <= 7 ? "text-[#eab308]" : "text-[#3d5068]",
                )}>
                  {dueToday ? "due today"
                   : overdue ? `${Math.abs(sub.days_until_charge!)}d overdue`
                   : `in ${sub.days_until_charge}d`}
                </span>
              </>
            )}
          </div>
        </div>

        {/* Amount */}
        <div className="text-right shrink-0">
          <div className="text-sm font-bold text-slate-100 tabular-nums font-mono">
            {fmtCurrency(sub.monthly_equivalent, sub.currency ?? "INR", true)}
          </div>
          <div className="text-[10px] text-[#3d5068] mt-0.5">/month</div>
        </div>

        {/* Confidence bar */}
        <div className="hidden md:flex flex-col items-end gap-1 shrink-0 w-14">
          <div className="w-full h-1 bg-[#1a2235] rounded-full overflow-hidden">
            <div
              className="h-full rounded-full"
              style={{
                width: `${sub.confidence * 100}%`,
                background: sub.confidence > 0.8 ? "#22c55e" : sub.confidence > 0.6 ? "#eab308" : "#f97316",
              }}
            />
          </div>
          <span className="text-[10px] text-[#3d5068] font-mono">{(sub.confidence * 100).toFixed(0)}%</span>
        </div>

        {/* Expand chevron */}
        <svg
          className={cn("w-3.5 h-3.5 text-[#2a3a54] shrink-0 transition-transform duration-200", expanded && "rotate-180")}
          fill="none" viewBox="0 0 24 24" stroke="currentColor"
        >
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 9l-7 7-7-7" />
        </svg>
      </div>

      {/* Expanded detail */}
      {expanded && (
        <div className="px-5 pb-4 ml-9 animate-fade-in">
          <div className="pl-[52px] border-l border-[#1e2a3a] flex items-center gap-3 flex-wrap">
            {sub.next_billing_date && (
              <span className="text-xs text-[#3d5068]">
                next: <span className="text-slate-400">{fmtDate(sub.next_billing_date, "dd MMM yyyy")}</span>
              </span>
            )}
            <span className="text-xs text-[#3d5068]">
              avg: <span className="text-slate-400 font-mono">{fmtCurrency(sub.avg_amount, sub.currency ?? "INR")}</span>
            </span>
            <span className="text-xs text-[#3d5068]">
              category: <span className="text-slate-400">{sub.category}</span>
            </span>
            {!isChurned && onCancel && (
              <button
                onClick={(e) => { e.stopPropagation(); onCancel(sub.merchant); }}
                className="ml-auto text-xs text-red-400/60 hover:text-red-400 transition-colors font-medium"
              >
                cancel
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Main Page
// ─────────────────────────────────────────────────────────────────────────────

export default function SubscriptionsPage() {
  const [portfolio,  setPortfolio]  = useState<Portfolio | null>(null);
  const [detected,   setDetected]   = useState<DetectedSub[]>([]);
  const [loading,    setLoading]    = useState(true);
  const [syncing,    setSyncing]    = useState(false);
  const [filter,     setFilter]     = useState<"all" | "active" | "churned">("active");
  const [sortBy,     setSortBy]     = useState<"cost" | "date" | "name">("cost");
  const mountedRef = useRef(true);

  useEffect(() => {
    fetchData();
    return () => { mountedRef.current = false; };
  }, []);

  async function fetchData() {
    setLoading(true);
    try {
      const [p, d] = await Promise.allSettled([
        subscriptionApi.portfolio(),
        subscriptionApi.detect(0.50),
      ]);
      if (!mountedRef.current) return;
      if (p.status === "fulfilled") setPortfolio(p.value as Portfolio);
      if (d.status === "fulfilled") setDetected((d.value as any).detected ?? []);
    } catch {
      toast.error("Failed to load subscriptions");
    } finally {
      if (mountedRef.current) setLoading(false);
    }
  }

  async function handleSync() {
    setSyncing(true);
    try {
      const res: any = await subscriptionApi.sync();
      toast.success(`Synced · ${res.created} new · ${res.updated} updated`);
      await fetchData();
    } catch {
      toast.error("Sync failed");
    } finally {
      setSyncing(false);
    }
  }

  async function handleCancel(name: string) {
    toast(`To cancel ${name}, go to the service directly.`, { icon: "ℹ️" });
  }

  // Derived data
  const displayed = detected
    .filter(s => filter === "all" ? true : filter === "active" ? !s.churn?.is_churned : s.churn?.is_churned)
    .sort((a, b) => {
      if (sortBy === "cost") return b.monthly_equivalent - a.monthly_equivalent;
      if (sortBy === "name") return (a.display_name || a.merchant).localeCompare(b.display_name || b.merchant);
      if (sortBy === "date") return (a.days_until_charge ?? 999) - (b.days_until_charge ?? 999);
      return 0;
    });

  const burden = portfolio?.income_burden_level ?? "low";
  const burdenCfg = BURDEN_CONFIG[burden];
  const activeCount = detected.filter(s => !s.churn?.is_churned).length;
  const churned = detected.filter(s => s.churn?.is_churned).length;
  const upcomingIn7 = (portfolio?.upcoming_charges ?? []).filter(c => c.days_until <= 7);

  // ── Skeleton ──────────────────────────────────────────────────────────────

  if (loading) {
    return (
      <DashboardLayout>
        <div className="animate-pulse space-y-4">
          <div className="h-8 w-48 bg-[#1a2235] rounded-lg" />
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            {[1,2,3].map(i => <div key={i} className="h-32 bg-[#1a2235] rounded-2xl" />)}
          </div>
          <div className="h-96 bg-[#1a2235] rounded-2xl" />
        </div>
      </DashboardLayout>
    );
  }

  // ── Main render ───────────────────────────────────────────────────────────

  return (
    <DashboardLayout>
      {/* ── Page Header ──────────────────────────────────────────────────── */}
      <div className="flex items-start justify-between mb-6">
        <div>
          <h1
            className="text-2xl font-bold tracking-tight text-slate-100"
            style={{ fontFamily: "'Syne', sans-serif" }}
          >
            Subscriptions
          </h1>
          <p className="text-sm text-[#3d5068] mt-1">
            {activeCount} active &nbsp;·&nbsp; {churned} churned &nbsp;·&nbsp; {detected.length} total detected
          </p>
        </div>
        <button
          onClick={handleSync}
          disabled={syncing}
          className={cn(
            "flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-medium transition-all",
            "bg-[#1a2235] border border-[#2a3a54] text-slate-300",
            "hover:border-[#3d5068] hover:text-slate-100",
            syncing && "opacity-60 pointer-events-none",
          )}
        >
          <svg
            className={cn("w-3.5 h-3.5", syncing && "animate-spin")}
            fill="none" viewBox="0 0 24 24" stroke="currentColor"
          >
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2}
              d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
          </svg>
          {syncing ? "Syncing…" : "Re-detect"}
        </button>
      </div>

      {/* ── KPI Row ──────────────────────────────────────────────────────── */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 mb-6">
        {[
          {
            label: "Monthly cost",
            value: fmtCurrency(portfolio?.total_monthly_cost ?? 0, "INR", true),
            sub: `₹${((portfolio?.total_annual_cost ?? 0) / 100).toFixed(0)}K/year`,
            accent: "#22c55e",
          },
          {
            label: "Income share",
            value: `${(portfolio?.pct_of_income ?? 0).toFixed(1)}%`,
            sub: burdenCfg.label + " burden",
            accent: burdenCfg.colour,
          },
          {
            label: "Due in 7 days",
            value: fmtCurrency(upcomingIn7.reduce((s, c) => s + c.amount, 0), "INR", true),
            sub: `${upcomingIn7.length} charge${upcomingIn7.length !== 1 ? "s" : ""}`,
            accent: upcomingIn7.length > 0 ? "#f97316" : "#3d5068",
          },
          {
            label: "Active services",
            value: String(activeCount),
            sub: `${churned} churned`,
            accent: "#3b82f6",
          },
        ].map((kpi, i) => (
          <div
            key={kpi.label}
            className="bg-[#0f1929] border border-[#1e2a3a] rounded-2xl p-5 relative overflow-hidden"
            style={{ animationDelay: `${i * 60}ms` }}
          >
            {/* Accent strip */}
            <div
              className="absolute top-0 left-0 right-0 h-[2px]"
              style={{ background: kpi.accent }}
            />
            <p className="text-[11px] font-mono uppercase tracking-widest text-[#3d5068] mb-2">
              {kpi.label}
            </p>
            <p className="text-2xl font-bold text-slate-100 tabular-nums leading-none"
               style={{ fontFamily: "'DM Mono', monospace" }}>
              {kpi.value}
            </p>
            <p className="text-xs text-[#3d5068] mt-1.5">{kpi.sub}</p>
          </div>
        ))}
      </div>

      {/* ── Main content grid ─────────────────────────────────────────────── */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">

        {/* ── LEFT: Subscription list ─────────────────────────────────── */}
        <div className="lg:col-span-2">
          <div className="bg-[#0b1120] border border-[#1e2a3a] rounded-2xl overflow-hidden">

            {/* List header */}
            <div className="flex items-center justify-between px-5 py-3 border-b border-[#1e2a3a]">
              {/* Filter tabs */}
              <div className="flex items-center gap-1 bg-[#0f1929] rounded-lg p-1 border border-[#1e2a3a]">
                {(["active", "all", "churned"] as const).map(f => (
                  <button
                    key={f}
                    onClick={() => setFilter(f)}
                    className={cn(
                      "px-3 py-1 rounded-md text-xs font-medium capitalize transition-all duration-150",
                      filter === f
                        ? "bg-[#1a2235] text-slate-200 shadow-sm"
                        : "text-[#3d5068] hover:text-slate-400",
                    )}
                  >
                    {f}
                  </button>
                ))}
              </div>

              {/* Sort */}
              <div className="flex items-center gap-2">
                <span className="text-[10px] font-mono text-[#3d5068] uppercase tracking-wider">sort</span>
                {(["cost", "date", "name"] as const).map(s => (
                  <button
                    key={s}
                    onClick={() => setSortBy(s)}
                    className={cn(
                      "text-[10px] font-mono uppercase tracking-wider transition-colors",
                      sortBy === s ? "text-[#22c55e]" : "text-[#3d5068] hover:text-slate-400",
                    )}
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>

            {/* Column labels */}
            <div className="flex items-center gap-4 px-5 py-2 border-b border-[#1e2a3a] bg-[#0f1929]">
              <span className="w-5 shrink-0" />
              <span className="w-9 shrink-0" />
              <span className="flex-1 text-[10px] font-mono uppercase tracking-widest text-[#2a3a54]">
                Service
              </span>
              <span className="text-right text-[10px] font-mono uppercase tracking-widest text-[#2a3a54] shrink-0">
                Cost/mo
              </span>
              <span className="hidden md:block text-right text-[10px] font-mono uppercase tracking-widest text-[#2a3a54] w-14 shrink-0">
                Conf.
              </span>
              <span className="w-3.5 shrink-0" />
            </div>

            {/* Rows */}
            {displayed.length > 0 ? (
              displayed.map((sub, i) => (
                <SubRow
                  key={`${sub.merchant}-${i}`}
                  sub={sub}
                  rank={i + 1}
                  onCancel={handleCancel}
                  style={{ animationDelay: `${i * 30}ms` }}
                />
              ))
            ) : (
              <div className="flex flex-col items-center justify-center py-16 text-center px-6">
                <div className="w-14 h-14 rounded-2xl bg-[#0f1929] border border-[#1e2a3a] flex items-center justify-center text-2xl mb-4">
                  📭
                </div>
                <p className="text-sm font-medium text-slate-400">No subscriptions detected</p>
                <p className="text-xs text-[#3d5068] mt-1 max-w-xs">
                  {filter === "churned"
                    ? "No churned subscriptions found."
                    : "Upload bank statements and run detection to identify recurring payments."}
                </p>
                {filter !== "all" && (
                  <button
                    onClick={() => setFilter("all")}
                    className="mt-3 text-xs text-[#22c55e] hover:text-[#4ade80] transition-colors"
                  >
                    Show all →
                  </button>
                )}
              </div>
            )}
          </div>
        </div>

        {/* ── RIGHT: Sidebar panels ───────────────────────────────────── */}
        <div className="space-y-4">

          {/* Burden meter */}
          <div className="bg-[#0b1120] border border-[#1e2a3a] rounded-2xl p-5">
            <p className="text-[11px] font-mono uppercase tracking-widest text-[#3d5068] mb-4">
              Income burden
            </p>
            <div className="flex items-center gap-4">
              <RingMeter
                value={portfolio?.pct_of_income ?? 0}
                max={25}
                size={84}
                strokeWidth={7}
                colour={burdenCfg.colour}
                track={burdenCfg.track}
              >
                <span
                  className="text-lg font-bold tabular-nums"
                  style={{ color: burdenCfg.colour, fontFamily: "'DM Mono', monospace" }}
                >
                  {(portfolio?.pct_of_income ?? 0).toFixed(1)}%
                </span>
              </RingMeter>
              <div>
                <p className="text-sm font-semibold" style={{ color: burdenCfg.colour }}>
                  {burdenCfg.label}
                </p>
                <p className="text-xs text-[#3d5068] mt-1 leading-relaxed">
                  of monthly income on subscriptions
                </p>
                <div className="flex items-center gap-3 mt-3">
                  {[
                    { label: "OK",   val: "≤5%",  ok: true },
                    { label: "High", val: ">10%",  ok: false },
                  ].map(t => (
                    <div key={t.label} className="flex items-center gap-1">
                      <span className="w-2 h-2 rounded-full" style={{ background: t.ok ? "#22c55e" : "#f97316" }} />
                      <span className="text-[10px] text-[#3d5068] font-mono">{t.val}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>

          {/* Category breakdown */}
          {Object.keys(portfolio?.category_breakdown ?? {}).length > 0 && (
            <div className="bg-[#0b1120] border border-[#1e2a3a] rounded-2xl p-5">
              <p className="text-[11px] font-mono uppercase tracking-widest text-[#3d5068] mb-4">
                By category
              </p>
              <div className="space-y-3">
                {Object.entries(portfolio!.category_breakdown)
                  .sort(([,a],[,b]) => b.monthly_cost - a.monthly_cost)
                  .map(([cat, data]) => (
                    <div key={cat} className="space-y-1.5">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-2">
                          <span
                            className="w-2 h-2 rounded-sm"
                            style={{ background: CAT_COLOURS[cat] ?? "#64748b" }}
                          />
                          <span className="text-xs text-slate-400">{cat}</span>
                          <span className="text-[10px] text-[#3d5068] font-mono">×{data.count}</span>
                        </div>
                        <span className="text-xs font-mono text-slate-300 tabular-nums">
                          {fmtCurrency(data.monthly_cost, "INR", true)}
                        </span>
                      </div>
                      <div className="h-1 bg-[#1e2a3a] rounded-full overflow-hidden">
                        <div
                          className="h-full rounded-full"
                          style={{
                            width: `${data.pct}%`,
                            background: CAT_COLOURS[cat] ?? "#64748b",
                            transition: "width 0.8s cubic-bezier(0.16,1,0.3,1)",
                          }}
                        />
                      </div>
                    </div>
                  ))}
              </div>
            </div>
          )}

          {/* Upcoming charges timeline */}
          {(portfolio?.upcoming_charges ?? []).length > 0 && (
            <div className="bg-[#0b1120] border border-[#1e2a3a] rounded-2xl p-5">
              <div className="flex items-center justify-between mb-4">
                <p className="text-[11px] font-mono uppercase tracking-widest text-[#3d5068]">
                  Upcoming (30d)
                </p>
                <p className="text-xs font-mono text-slate-400 tabular-nums">
                  {fmtCurrency(portfolio!.upcoming_total, "INR", true)}
                </p>
              </div>

              {/* Timeline */}
              <div className="space-y-0 relative">
                {/* Vertical line */}
                <div className="absolute left-3.5 top-3 bottom-3 w-px bg-[#1e2a3a]" />

                {portfolio!.upcoming_charges.slice(0, 8).map((charge, i) => {
                  const urgent = charge.days_until <= 3;
                  const today  = charge.days_until === 0;
                  return (
                    <div key={i} className="flex items-start gap-4 py-2.5 relative">
                      {/* Timeline dot */}
                      <div
                        className="w-2 h-2 rounded-full mt-1 z-10 shrink-0"
                        style={{
                          background: today   ? "#f97316"
                                    : urgent  ? "#eab308"
                                    : "#2a3a54",
                          boxShadow: today ? "0 0 8px #f97316" : undefined,
                        }}
                      />
                      {/* Content */}
                      <div className="flex-1 flex items-baseline justify-between min-w-0 ml-1">
                        <div className="min-w-0">
                          <p className="text-xs font-medium text-slate-300 truncate">
                            {charge.logo_emoji && <span className="mr-1">{charge.logo_emoji}</span>}
                            {charge.merchant}
                          </p>
                          <p className="text-[10px] text-[#3d5068] font-mono mt-0.5">
                            {today   ? "today"
                             : charge.days_until === 1 ? "tomorrow"
                             : `in ${charge.days_until}d`}
                            {" · "}{charge.charge_date}
                          </p>
                        </div>
                        <span className="text-xs font-mono font-semibold text-slate-200 tabular-nums shrink-0 ml-3">
                          {fmtCurrency(charge.amount, charge.currency, true)}
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Alerts */}
          {(portfolio?.alerts ?? []).length > 0 && (
            <div className="bg-[#0b1120] border border-[#1e2a3a] rounded-2xl p-5">
              <p className="text-[11px] font-mono uppercase tracking-widest text-[#3d5068] mb-3">
                Alerts
              </p>
              <div className="space-y-2">
                {portfolio!.alerts.slice(0, 4).map((alert, i) => {
                  const sevColour = alert.severity === "critical" ? "#ef4444"
                    : alert.severity === "warning" ? "#f97316" : "#3b82f6";
                  return (
                    <div
                      key={i}
                      className="rounded-xl p-3 border"
                      style={{
                        background: `${sevColour}08`,
                        borderColor: `${sevColour}25`,
                      }}
                    >
                      <p className="text-xs font-semibold" style={{ color: sevColour }}>
                        {alert.title}
                      </p>
                      <p className="text-[11px] text-[#64748b] mt-0.5 leading-relaxed">
                        {alert.message}
                      </p>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Optimisation tips */}
          {(portfolio?.optimisation_tips ?? []).length > 0 && (
            <div className="bg-[#0b1120] border border-[#1e2a3a] rounded-2xl p-5">
              <p className="text-[11px] font-mono uppercase tracking-widest text-[#3d5068] mb-3">
                Save money
              </p>
              <div className="space-y-3">
                {portfolio!.optimisation_tips.slice(0, 3).map((tip, i) => (
                  <div key={i} className="flex items-start gap-3">
                    <div className="w-6 h-6 rounded-lg bg-[#14532d] border border-[#166534] flex items-center justify-center shrink-0 mt-0.5">
                      <svg className="w-3 h-3 text-[#22c55e]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
                      </svg>
                    </div>
                    <div className="min-w-0">
                      <p className="text-xs font-medium text-slate-300">{tip.title}</p>
                      <p className="text-[11px] text-[#3d5068] mt-0.5 leading-relaxed">{tip.message}</p>
                      <p className="text-[10px] font-mono text-[#22c55e] mt-1">
                        save {fmtCurrency(tip.saving_per_month, "INR", true)}/mo
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Empty right panel state */}
          {detected.length === 0 && !portfolio && (
            <div className="bg-[#0b1120] border border-[#1e2a3a] rounded-2xl p-8 text-center">
              <p className="text-sm text-slate-400 font-medium">No data yet</p>
              <p className="text-xs text-[#3d5068] mt-1">Upload bank statements to begin.</p>
              <button
                onClick={handleSync}
                className="mt-4 text-xs text-[#22c55e] hover:text-[#4ade80] transition-colors font-medium"
              >
                Run detection →
              </button>
            </div>
          )}
        </div>

      </div>{/* /main grid */}
    </DashboardLayout>
  );
}
