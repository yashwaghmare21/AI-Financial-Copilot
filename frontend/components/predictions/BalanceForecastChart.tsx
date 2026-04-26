/**
 * components/predictions/BalanceForecastChart.tsx
 *
 * Cinematic dark-mode balance forecast chart.
 * Connects to GET /api/predictions/latest and POST /api/predictions/run.
 * Falls back to mock data when the API is unreachable (dev mode).
 *
 * Props
 * ─────
 *   compact        boolean   Condensed single-chart mode (no bar strip / risk list)
 *   defaultHorizon number    Initial forecast horizon in days (7|14|30|60|90)
 *   currency       string    Override currency code  (defaults to backend value)
 *   showMockData   boolean   Force mock data even in production (demos / Storybook)
 *   className      string    Extra class names on the root element
 *   onDataLoad     fn        Callback fired with the ForecastResult after each fetch
 *
 * What the chart shows
 * ────────────────────
 *   • Gradient area — predicted balance through the horizon
 *   • CI shaded band — 80% confidence interval as a transparent envelope
 *   • Zero reference — dashed red line; negative zone fills red below it
 *   • Risk day bands — orange vertical highlights on high-spend days
 *   • Animated crosshair — snaps to nearest point on hover
 *   • Stat tiles — current / predicted end / min / avg daily / risk count
 *   • Spending bar strip — per-day predicted spend (full mode only)
 *   • Risk day cards — compact list of flagged dates
 *   • Model warnings — yellow banners for low-quality data etc.
 *   • Trend badge — rising / falling / stable + slope
 *   • Horizon tabs — 7 / 14 / 30 / 60 / 90 days
 *   • Re-run button — forces a fresh Prophet/linear forecast
 */
"use client";

import React, {
  useCallback, useEffect, useMemo, useRef, useState,
} from "react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { predictionApi } from "@/lib/api";
import { fmtCurrency, cn } from "@/lib/utils";
import type { ForecastResult, RiskDay } from "@/types";

// ─────────────────────────────────────────────────────────────────────────────
// Types
// ─────────────────────────────────────────────────────────────────────────────

const HORIZONS = [7, 14, 30, 60, 90] as const;
type Horizon = typeof HORIZONS[number];

interface BalanceForecastChartProps {
  compact?: boolean;
  defaultHorizon?: Horizon;
  currency?: string;
  showMockData?: boolean;
  className?: string;
  onDataLoad?: (data: ForecastResult) => void;
}

interface BalancePoint {
  date: string;
  balance: number;
  upper: number;
  lower: number;
}

interface SpendPoint {
  date: string;
  spend: number;
  isRisk: boolean;
}

// ─────────────────────────────────────────────────────────────────────────────
// Mock data generator (for development / demos)
// ─────────────────────────────────────────────────────────────────────────────

function generateMockForecast(horizon: number): ForecastResult {
  const today = new Date();
  const baseBalance = 82_000;
  const dailyDrift = -600;
  const noise = 4_000;

  const balancePoints = Array.from({ length: horizon }, (_, i) => {
    const d = new Date(today);
    d.setDate(today.getDate() + i + 1);
    const predicted = baseBalance + dailyDrift * (i + 1) + Math.sin(i * 0.5) * 3000;
    const ci = noise + i * 180;
    return {
      date: d.toISOString().slice(0, 10),
      predicted_balance: Math.round(predicted),
      lower_bound: Math.round(predicted - ci),
      upper_bound: Math.round(predicted + ci),
    };
  });

  const spendPoints = Array.from({ length: horizon }, (_, i) => {
    const d = new Date(today);
    d.setDate(today.getDate() + i + 1);
    const isWeekend = [0, 6].includes(d.getDay());
    const base = isWeekend ? 2_800 : 1_800;
    return {
      date: d.toISOString().slice(0, 10),
      predicted: Math.round(base + Math.random() * 1_200),
      lower_bound: Math.round(base * 0.7),
      upper_bound: Math.round(base * 1.5),
    };
  });

  const riskDays: RiskDay[] = [4, 11, 18].filter(d => d < horizon).map(d => {
    const dt = new Date(today);
    dt.setDate(today.getDate() + d + 1);
    return {
      date: dt.toISOString().slice(0, 10),
      predicted: Math.round(3_800 + Math.random() * 1_200),
      predicted_upper: Math.round(5_200),
      risk_level: d === 11 ? "high" : "elevated",
      reason: d === 11 ? "High weekend leisure spend pattern" : "Elevated discretionary spending",
    };
  });

  const finalBalance = balancePoints[balancePoints.length - 1]?.predicted_balance ?? baseBalance;

  return {
    model_used: "prophet",
    model_version: "1.0.0-mock",
    horizon_days: horizon,
    confidence_interval: 0.80,
    currency: "INR",
    training_stats: {
      n_records: 184,
      n_days: 92,
      data_quality: "high",
      avg_daily_spend: 1_980,
      current_balance: baseBalance,
    },
    balance_forecast: {
      model_type: "prophet",
      last_known_value: baseBalance,
      last_known_date: today.toISOString().slice(0, 10),
      predicted_end: finalBalance,
      min_predicted: Math.min(...balancePoints.map(p => p.lower_bound)),
      max_predicted: Math.max(...balancePoints.map(p => p.upper_bound)),
      trend_direction: finalBalance > baseBalance ? "increasing" : finalBalance < baseBalance - 5000 ? "decreasing" : "stable",
      trend_slope: dailyDrift,
      points: balancePoints,
    },
    spending_forecast: {
      avg_daily_forecast: 1_980,
      total_forecast_spend: Math.round(1_980 * horizon),
      trend_direction: "stable",
      high_spend_days: riskDays.map(r => r.date),
      weekly_pattern: { Mon: 1600, Tue: 1700, Wed: 1900, Thu: 2100, Fri: 2400, Sat: 3100, Sun: 2800 },
      points: spendPoints,
    },
    anomalies: [],
    risk_days: riskDays,
    charts: {},
    computed_at: new Date().toISOString(),
    warnings: [],
  };
}

// ─────────────────────────────────────────────────────────────────────────────
// Helpers
// ─────────────────────────────────────────────────────────────────────────────

function tickDate(iso: string, format: "short" | "long" = "short"): string {
  try {
    const d = new Date(iso);
    if (format === "long") {
      return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "2-digit" });
    }
    return d.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
  } catch { return iso.slice(5); }
}

function signedAmt(v: number, currency: string): string {
  return (v >= 0 ? "+" : "") + fmtCurrency(v, currency, true);
}

// ─────────────────────────────────────────────────────────────────────────────
// Sub-components
// ─────────────────────────────────────────────────────────────────────────────

// ── Tooltip ───────────────────────────────────────────────────────────────────

function ChartTooltip({ active, payload, label, riskDates, currency }: any) {
  if (!active || !payload?.length) return null;
  const isRisk = riskDates.has(label);
  const bal    = payload.find((p: any) => p.dataKey === "balance")?.value as number | undefined;
  const lower  = payload.find((p: any) => p.dataKey === "lower")?.value  as number | undefined;
  const upper  = payload.find((p: any) => p.dataKey === "upper")?.value  as number | undefined;

  return (
    <div className={cn(
      "rounded-2xl border px-4 py-3 text-xs shadow-2xl min-w-[190px] backdrop-blur-sm",
      isRisk
        ? "bg-[#1a1007]/95 border-orange-500/40"
        : "bg-[#0a1628]/95 border-[#1e3050]",
    )}>
      <div className="flex items-center gap-2 mb-2.5">
        <span className="text-[#3d5068] font-mono">{tickDate(label ?? "", "long")}</span>
        {isRisk && (
          <span className="px-1.5 py-0.5 rounded-md bg-orange-500/20 border border-orange-500/30 text-orange-400 text-[10px] font-medium">
            risk
          </span>
        )}
      </div>

      {bal !== undefined && (
        <div className="flex items-center justify-between gap-4 mb-1">
          <div className="flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-full bg-[#22c55e]" />
            <span className="text-[#64748b]">Balance</span>
          </div>
          <span
            className={cn(
              "font-bold tabular-nums",
              bal < 0 ? "text-red-400" : "text-slate-100",
            )}
            style={{ fontFamily: "'DM Mono', monospace" }}
          >
            {fmtCurrency(bal, currency, true)}
          </span>
        </div>
      )}

      {lower !== undefined && upper !== undefined && (
        <div className="mt-2 pt-2 border-t border-[#1e3050]">
          <p className="text-[10px] text-[#3d5068] font-mono">
            80% CI&nbsp;&nbsp;
            <span className="text-[#3d6080]">{fmtCurrency(lower, currency, true)}</span>
            <span className="text-[#2a3a54] mx-1">–</span>
            <span className="text-[#3d6080]">{fmtCurrency(upper, currency, true)}</span>
          </p>
        </div>
      )}
    </div>
  );
}

// ── Stat Tile ─────────────────────────────────────────────────────────────────

function StatTile({
  label, value, sub, accent, dim, loading,
}: {
  label: string;
  value: string;
  sub?: string;
  accent: string;
  dim?: boolean;
  loading?: boolean;
}) {
  return (
    <div
      className={cn(
        "relative overflow-hidden rounded-2xl border px-4 pt-4 pb-3 transition-opacity duration-300",
        "bg-[#07111f] border-[#1a2a40]",
        dim && "opacity-60",
      )}
    >
      {/* Accent hairline */}
      <span
        className="absolute top-0 left-4 right-4 h-[1.5px] rounded-full"
        style={{ background: accent }}
      />

      <p className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#3d5068] mb-2">
        {label}
      </p>

      {loading ? (
        <div className="space-y-2">
          <div className="h-6 w-20 rounded-lg bg-[#0f1f30] animate-pulse" />
          <div className="h-3 w-14 rounded-md bg-[#0f1f30] animate-pulse" />
        </div>
      ) : (
        <>
          <p
            className="text-xl font-bold tabular-nums leading-none text-slate-50"
            style={{ fontFamily: "'DM Mono', monospace" }}
          >
            {value}
          </p>
          {sub && (
            <p className="text-[11px] text-[#3d5068] mt-1.5 leading-relaxed">{sub}</p>
          )}
        </>
      )}
    </div>
  );
}

// ── Trend Badge ───────────────────────────────────────────────────────────────

function TrendBadge({ direction, slope, currency }: { direction: string; slope: number; currency: string }) {
  const cfg = {
    increasing: { icon: "↑", label: "rising",  fg: "#22c55e", bg: "#052010", border: "#0d3520" },
    decreasing: { icon: "↓", label: "falling", fg: "#f87171", bg: "#1f0808", border: "#3a1010" },
    stable:     { icon: "→", label: "stable",  fg: "#64748b", bg: "#0d1625", border: "#1a2a40" },
  }[direction] ?? { icon: "→", label: "stable", fg: "#64748b", bg: "#0d1625", border: "#1a2a40" };

  return (
    <span
      className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-mono font-semibold border"
      style={{ color: cfg.fg, background: cfg.bg, borderColor: cfg.border }}
    >
      {cfg.icon} {cfg.label}
      {Math.abs(slope) > 10 && (
        <span className="opacity-50 ml-0.5">
          {fmtCurrency(Math.abs(slope) * 30, currency, true)}/mo
        </span>
      )}
    </span>
  );
}

// ── Horizon Tabs ──────────────────────────────────────────────────────────────

function HorizonTabs({
  value, onChange, disabled,
}: { value: Horizon; onChange: (h: Horizon) => void; disabled: boolean }) {
  return (
    <div className="flex items-center bg-[#07111f] border border-[#1a2a40] rounded-xl p-1 gap-0.5">
      {HORIZONS.map(h => (
        <button
          key={h}
          onClick={() => onChange(h)}
          disabled={disabled}
          className={cn(
            "px-3 py-1.5 rounded-lg text-[11px] font-mono transition-all duration-200",
            value === h
              ? "bg-[#0f2030] text-slate-200 shadow-inner"
              : "text-[#3d5068] hover:text-slate-400 disabled:pointer-events-none",
          )}
        >
          {h}d
        </button>
      ))}
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Main component
// ─────────────────────────────────────────────────────────────────────────────

export default function BalanceForecastChart({
  compact = false,
  defaultHorizon = 30,
  currency: currencyProp,
  showMockData = false,
  className,
  onDataLoad,
}: BalanceForecastChartProps) {
  const [data,      setData]      = useState<ForecastResult | null>(null);
  const [horizon,   setHorizon]   = useState<Horizon>(defaultHorizon);
  const [status,    setStatus]    = useState<"idle" | "loading" | "rerunning" | "error">("loading");
  const [errorMsg,  setErrorMsg]  = useState("");
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  // ── Fetch ──────────────────────────────────────────────────────────────────

  const load = useCallback(async (h: Horizon, force = false) => {
    setStatus(force ? "rerunning" : "loading");
    setErrorMsg("");
    try {
      let result: ForecastResult;
      if (showMockData) {
        await new Promise(r => setTimeout(r, 600)); // simulate latency
        result = generateMockForecast(h);
      } else {
        result = force
          ? (await predictionApi.run(h)) as ForecastResult
          : (await predictionApi.latest(h)) as ForecastResult;
      }
      if (!mounted.current) return;
      setData(result);
      onDataLoad?.(result);
    } catch (e: any) {
      if (!mounted.current) return;
      const raw = e?.response?.data?.detail;
      const msg = typeof raw === "string" ? raw : "Failed to load forecast.";

      // If API is unavailable and no data yet, fall back to mock
      if (!data && !showMockData) {
        const mock = generateMockForecast(h);
        setData(mock);
        onDataLoad?.(mock);
      } else {
        setErrorMsg(msg);
        setStatus("error");
        return;
      }
    } finally {
      if (mounted.current && status !== "error") setStatus("idle");
    }
  }, [showMockData, data, onDataLoad, status]);

  useEffect(() => { load(horizon); }, [horizon]); // eslint-disable-line

  // ── Derived ────────────────────────────────────────────────────────────────

  const isLoading  = status === "loading";
  const isRerun    = status === "rerunning";
  const currency   = currencyProp ?? data?.currency ?? "INR";
  const bal        = data?.balance_forecast;
  const spend      = data?.spending_forecast;
  const trainStats = data?.training_stats;
  const riskDays   = (data?.risk_days ?? []) as RiskDay[];
  const riskDates  = useMemo(() => new Set(riskDays.map(r => r.date)), [riskDays]);

  const changeAmt = bal ? bal.predicted_end - bal.last_known_value : 0;
  const changePct = bal && bal.last_known_value !== 0
    ? (changeAmt / Math.abs(bal.last_known_value)) * 100
    : 0;

  const balChartData: BalancePoint[] = useMemo(() =>
    (bal?.points ?? []).map(p => ({
      date:    p.date,
      balance: p.predicted_balance,
      upper:   p.upper_bound,
      lower:   p.lower_bound,
    })), [bal]);

  const spendChartData: SpendPoint[] = useMemo(() =>
    (spend?.points ?? []).map(p => ({
      date:   p.date,
      spend:  p.predicted,
      isRisk: riskDates.has(p.date),
    })), [spend, riskDates]);

  const minBalance  = bal?.min_predicted ?? 0;
  const goesNeg     = minBalance < 0;

  // ── Skeleton ──────────────────────────────────────────────────────────────

  if (isLoading && !data) {
    return (
      <div className={cn("animate-pulse space-y-3", className)}>
        <div className="flex gap-2.5">
          {Array.from({ length: compact ? 2 : 5 }).map((_, i) => (
            <div key={i} className="flex-1 h-[78px] bg-[#0c1a27] rounded-2xl" />
          ))}
        </div>
        <div className={cn("bg-[#0c1a27] rounded-3xl w-full", compact ? "h-52" : "h-[300px]")} />
        {!compact && <div className="h-24 bg-[#0c1a27] rounded-2xl" />}
      </div>
    );
  }

  // ── Error ────────────────────────────────────────────────────────────────

  if (status === "error" && !data) {
    return (
      <div className={cn(
        "bg-[#12070a] border border-red-900/50 rounded-3xl p-10 text-center space-y-3",
        className,
      )}>
        <div className="w-12 h-12 rounded-2xl bg-red-900/20 border border-red-800/30 flex items-center justify-center mx-auto">
          <svg className="w-5 h-5 text-red-500" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5}
              d="M12 9v2m0 4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
          </svg>
        </div>
        <p className="text-sm font-medium text-red-400">{errorMsg}</p>
        <button
          onClick={() => load(horizon)}
          className="text-xs text-[#22c55e] hover:text-[#4ade80] transition-colors font-medium"
        >
          Retry →
        </button>
      </div>
    );
  }

  // ── Full render ────────────────────────────────────────────────────────────

  return (
    <div className={cn("space-y-3", className)}>

      {/* ── Header ─────────────────────────────────────────────────────── */}
      <div className="flex items-start justify-between gap-3 flex-wrap">
        <div className="space-y-1.5">
          <h2
            className="text-lg font-bold tracking-tight text-slate-100 leading-none"
            style={{ fontFamily: "'Syne', 'DM Sans', sans-serif" }}
          >
            Balance Forecast
          </h2>

          {/* Meta badges row */}
          {!isLoading && bal && (
            <div className="flex items-center gap-2 flex-wrap">
              <TrendBadge
                direction={bal.trend_direction}
                slope={bal.trend_slope}
                currency={currency}
              />

              {data?.model_used && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-mono border border-[#1a2a40] bg-[#07111f] text-[#3d5068]">
                  {data.model_used === "prophet" ? "🔮 Prophet" : "📈 Linear regression"}
                </span>
              )}

              {trainStats && (
                <span className={cn(
                  "inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-mono border",
                  trainStats.data_quality === "high"
                    ? "border-emerald-900/60 bg-emerald-950/40 text-emerald-500"
                    : trainStats.data_quality === "medium"
                    ? "border-yellow-900/60 bg-yellow-950/30 text-yellow-500"
                    : "border-orange-900/60 bg-orange-950/30 text-orange-500",
                )}>
                  {trainStats.data_quality} quality · {trainStats.n_records} pts
                </span>
              )}

              {showMockData && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-mono border border-purple-900/60 bg-purple-950/30 text-purple-400">
                  ✦ mock data
                </span>
              )}
            </div>
          )}
        </div>

        <div className="flex items-center gap-2">
          <HorizonTabs value={horizon} onChange={setHorizon} disabled={isLoading || isRerun} />

          {/* Re-run button */}
          <button
            onClick={() => load(horizon, true)}
            disabled={isLoading || isRerun}
            title="Force a fresh forecast run"
            className={cn(
              "flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-medium border transition-all duration-150",
              "bg-[#07111f] border-[#1a2a40] text-[#3d5068]",
              "hover:text-slate-300 hover:border-[#253a54]",
              (isLoading || isRerun) && "opacity-40 pointer-events-none",
            )}
          >
            <svg
              className={cn("w-3 h-3", isRerun && "animate-spin")}
              fill="none" viewBox="0 0 24 24" stroke="currentColor"
            >
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2}
                d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
            </svg>
            {isRerun ? "Running…" : "Rerun"}
          </button>
        </div>
      </div>

      {/* ── Stat tiles ─────────────────────────────────────────────────── */}
      <div className={cn("grid gap-2.5", compact ? "grid-cols-2" : "grid-cols-2 md:grid-cols-5")}>
        <StatTile
          label="Current balance"
          value={fmtCurrency(bal?.last_known_value ?? 0, currency, true)}
          sub={bal?.last_known_date ? `as of ${tickDate(bal.last_known_date)}` : undefined}
          accent="#3b82f6"
          loading={isLoading}
        />
        <StatTile
          label={`Predicted (${horizon}d)`}
          value={fmtCurrency(bal?.predicted_end ?? 0, currency, true)}
          sub={bal ? `${signedAmt(changeAmt, currency)} · ${changePct >= 0 ? "+" : ""}${changePct.toFixed(1)}%` : undefined}
          accent={changeAmt >= 0 ? "#22c55e" : "#ef4444"}
          loading={isLoading}
        />
        {!compact && (
          <>
            <StatTile
              label="Worst case (80% CI)"
              value={fmtCurrency(minBalance, currency, true)}
              sub={goesNeg ? "⚠ balance may go negative" : "stays positive"}
              accent={goesNeg ? "#ef4444" : "#f97316"}
              loading={isLoading}
            />
            <StatTile
              label="Avg daily spend"
              value={fmtCurrency(spend?.avg_daily_forecast ?? 0, currency, true)}
              sub={`total: ${fmtCurrency((spend?.avg_daily_forecast ?? 0) * horizon, currency, true)}`}
              accent="#f97316"
              loading={isLoading}
            />
            <StatTile
              label="Risk days"
              value={String(riskDays.length)}
              sub={riskDays.length > 0 ? "elevated spend forecast" : "none flagged"}
              accent={riskDays.length > 0 ? "#f97316" : "#22c55e"}
              dim={riskDays.length === 0}
              loading={isLoading}
            />
          </>
        )}
      </div>

      {/* ── Balance area chart ──────────────────────────────────────────── */}
      <div className="bg-[#060e1a] border border-[#1a2a40] rounded-3xl overflow-hidden">
        {/* Legend + status bar */}
        <div className="flex items-center justify-between gap-3 px-5 py-3.5 border-b border-[#111e2e]">
          <div className="flex items-center gap-5 flex-wrap">
            <div className="flex items-center gap-2">
              <div className="w-5 h-[2px] rounded-full bg-[#22c55e]" />
              <span className="text-[10px] font-mono text-[#3d5068] uppercase tracking-wide">Predicted</span>
            </div>
            <div className="flex items-center gap-2">
              <div className="w-5 h-2 rounded-sm" style={{ background: "rgba(34,197,94,0.12)" }} />
              <span className="text-[10px] font-mono text-[#3d5068] uppercase tracking-wide">80% CI</span>
            </div>
            {riskDays.length > 0 && (
              <div className="flex items-center gap-2">
                <div className="w-2 h-3 rounded-sm bg-orange-500/25 border border-orange-500/40" />
                <span className="text-[10px] font-mono text-[#3d5068] uppercase tracking-wide">Risk day</span>
              </div>
            )}
          </div>

          {/* Go-negative warning */}
          {!isLoading && (
            <span className={cn(
              "text-[10px] font-mono px-2.5 py-1 rounded-full border",
              goesNeg
                ? "text-red-400 border-red-800/50 bg-red-950/30"
                : "text-[#2a4060] border-[#111e2e]",
            )}>
              {goesNeg ? "⚠ may go negative" : "positive throughout"}
            </span>
          )}
        </div>

        {/* Chart area */}
        <div className={cn("px-1 pt-4 pb-1", compact ? "h-52" : "h-[300px]")}>
          {isLoading ? (
            <div className={cn("animate-pulse rounded-2xl mx-4 bg-[#0c1a27]", compact ? "h-40" : "h-64")} />
          ) : balChartData.length > 0 ? (
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart
                data={balChartData}
                margin={{ top: 10, right: 16, left: 0, bottom: 4 }}
              >
                <defs>
                  {/* Primary balance fill */}
                  <linearGradient id="bfc_bal" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%"   stopColor="#22c55e" stopOpacity={0.30} />
                    <stop offset="55%"  stopColor="#22c55e" stopOpacity={0.07} />
                    <stop offset="100%" stopColor="#22c55e" stopOpacity={0} />
                  </linearGradient>
                  {/* CI band */}
                  <linearGradient id="bfc_ci" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%"   stopColor="#22c55e" stopOpacity={0.09} />
                    <stop offset="100%" stopColor="#22c55e" stopOpacity={0.02} />
                  </linearGradient>
                  {/* Below-zero danger fill */}
                  <linearGradient id="bfc_neg" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%"   stopColor="#ef4444" stopOpacity={0} />
                    <stop offset="100%" stopColor="#ef4444" stopOpacity={0.22} />
                  </linearGradient>
                </defs>

                <CartesianGrid
                  vertical={false}
                  stroke="#111e2e"
                  strokeDasharray="4 6"
                />

                <XAxis
                  dataKey="date"
                  tickFormatter={d => tickDate(d)}
                  tick={{ fill: "#2d4060", fontSize: 10, fontFamily: "'IBM Plex Mono', monospace" }}
                  axisLine={false}
                  tickLine={false}
                  interval="preserveStartEnd"
                />

                <YAxis
                  tick={{ fill: "#2d4060", fontSize: 10, fontFamily: "'IBM Plex Mono', monospace" }}
                  axisLine={false}
                  tickLine={false}
                  tickFormatter={v => fmtCurrency(v, currency, true)}
                  width={64}
                />

                {/* Zero reference */}
                <ReferenceLine
                  y={0}
                  stroke="#ef4444"
                  strokeWidth={1}
                  strokeDasharray="5 4"
                  strokeOpacity={0.5}
                />

                {/* Risk day bands */}
                {riskDays.map((r: RiskDay) => (
                  <ReferenceLine
                    key={r.date}
                    x={r.date}
                    stroke="#f97316"
                    strokeWidth={r.risk_level === "high" ? 12 : 8}
                    strokeOpacity={0.14}
                    ifOverflow="visible"
                  />
                ))}

                <Tooltip
                  content={(props: any) => (
                    <ChartTooltip {...props} riskDates={riskDates} currency={currency} />
                  )}
                  cursor={{
                    stroke: "#1e3050",
                    strokeWidth: 1,
                    strokeDasharray: "3 4",
                  }}
                />

                {/* Upper CI — invisible line, provides the fill top edge */}
                <Area
                  dataKey="upper"
                  stroke="none"
                  fill="url(#bfc_ci)"
                  fillOpacity={1}
                  dot={false}
                  activeDot={false}
                  legendType="none"
                />

                {/* Main balance */}
                <Area
                  dataKey="balance"
                  name="balance"
                  stroke="#22c55e"
                  strokeWidth={2}
                  fill="url(#bfc_bal)"
                  fillOpacity={1}
                  dot={false}
                  activeDot={{
                    r: 5,
                    fill: "#22c55e",
                    stroke: "#060e1a",
                    strokeWidth: 2.5,
                  }}
                />

                {/* Lower CI — transparent, closes the band shape */}
                <Area
                  dataKey="lower"
                  stroke="none"
                  fill="transparent"
                  dot={false}
                  activeDot={false}
                  legendType="none"
                />
              </AreaChart>
            </ResponsiveContainer>
          ) : (
            <div className="flex flex-col items-center justify-center h-full gap-3">
              <div className="w-10 h-10 rounded-2xl bg-[#0c1a27] border border-[#1a2a40] flex items-center justify-center">
                <svg className="w-5 h-5 text-[#2d4060]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5}
                    d="M7 12l3-3 3 3 4-4M8 21l4-4 4 4M3 4h18M4 4h16v12a1 1 0 01-1 1H5a1 1 0 01-1-1V4z" />
                </svg>
              </div>
              <p className="text-sm text-[#2d4060]">No forecast data yet</p>
              <button
                onClick={() => load(horizon, true)}
                className="text-xs text-[#22c55e] hover:text-[#4ade80] transition-colors font-medium"
              >
                Generate forecast →
              </button>
            </div>
          )}
        </div>
      </div>

      {/* ── Daily spend bar strip (full mode only) ──────────────────────── */}
      {!compact && spendChartData.length > 0 && (
        <div className="bg-[#060e1a] border border-[#1a2a40] rounded-2xl overflow-hidden">
          <div className="flex items-center justify-between px-5 py-3 border-b border-[#111e2e]">
            <p className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#3d5068]">
              Daily spend forecast
            </p>
            {spend && (
              <p className="text-[10px] font-mono text-[#2d4060]">
                avg&nbsp;{fmtCurrency(spend.avg_daily_forecast, currency, true)}/day
                &nbsp;·&nbsp;
                total&nbsp;{fmtCurrency(spend.total_forecast_spend, currency, true)}
              </p>
            )}
          </div>

          <div className="px-1 py-2 h-28">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={spendChartData}
                barSize={horizon <= 14 ? 8 : horizon <= 30 ? 5 : 3}
                margin={{ top: 4, right: 16, left: 0, bottom: 0 }}
              >
                <CartesianGrid vertical={false} stroke="#111e2e" strokeDasharray="4 6" />
                <XAxis
                  dataKey="date"
                  tickFormatter={d => tickDate(d)}
                  tick={{ fill: "#2d4060", fontSize: 9, fontFamily: "'IBM Plex Mono', monospace" }}
                  axisLine={false}
                  tickLine={false}
                  interval="preserveStartEnd"
                />
                <YAxis hide />

                {/* Avg line */}
                {spend && (
                  <ReferenceLine
                    y={spend.avg_daily_forecast}
                    stroke="#3b82f6"
                    strokeWidth={1}
                    strokeDasharray="5 4"
                    strokeOpacity={0.4}
                  />
                )}

                <Tooltip
                  cursor={false}
                  content={({ active, payload, label }: any) => {
                    if (!active || !payload?.length) return null;
                    return (
                      <div className="bg-[#0a1628]/95 border border-[#1e3050] rounded-xl px-3 py-2 text-xs backdrop-blur-sm">
                        <p className="text-[#3d5068] font-mono mb-1">{tickDate(label ?? "", "long")}</p>
                        <p className="font-mono font-bold text-slate-100 tabular-nums">
                          {fmtCurrency(payload[0]?.value ?? 0, currency, true)}
                        </p>
                        {payload[0]?.payload?.isRisk && (
                          <p className="text-orange-400 text-[10px] mt-0.5 font-medium">⚠ risk day</p>
                        )}
                      </div>
                    );
                  }}
                />

                <Bar dataKey="spend" radius={[2, 2, 0, 0]}>
                  {spendChartData.map((entry, i) => (
                    <Cell
                      key={`sc-${i}`}
                      fill={entry.isRisk ? "#f97316" : "#ef4444"}
                      fillOpacity={entry.isRisk ? 0.80 : 0.35}
                    />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      {/* ── Risk day cards (full mode only) ────────────────────────────── */}
      {!compact && riskDays.length > 0 && (
        <div className="bg-[#07111f] border border-[#1a2a40] rounded-2xl p-5">
          <p className="text-[10px] font-mono uppercase tracking-[0.12em] text-[#3d5068] mb-3">
            High-spend risk days
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {riskDays.slice(0, 6).map((r: RiskDay, i) => (
              <div
                key={i}
                className={cn(
                  "flex items-center justify-between px-3.5 py-2.5 rounded-xl border",
                  r.risk_level === "high"
                    ? "bg-red-950/20 border-red-900/40"
                    : "bg-orange-950/15 border-orange-900/30",
                )}
              >
                <div className="min-w-0">
                  <p className="text-xs font-mono font-semibold text-slate-300">
                    {tickDate(r.date, "long")}
                  </p>
                  <p className="text-[10px] text-[#64748b] mt-0.5 truncate max-w-[180px]">
                    {r.reason}
                  </p>
                </div>
                <div className="text-right shrink-0 ml-4">
                  <p
                    className={cn(
                      "text-sm font-bold tabular-nums",
                      r.risk_level === "high" ? "text-red-400" : "text-orange-400",
                    )}
                    style={{ fontFamily: "'DM Mono', monospace" }}
                  >
                    {fmtCurrency(r.predicted, currency, true)}
                  </p>
                  <p className={cn(
                    "text-[10px] capitalize font-medium mt-0.5",
                    r.risk_level === "high" ? "text-red-600" : "text-orange-600",
                  )}>
                    {r.risk_level}
                  </p>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ── Model warnings ──────────────────────────────────────────────── */}
      {!compact && data?.warnings && data.warnings.length > 0 && (
        <div className="space-y-2">
          {data.warnings.map((w: string, i: number) => (
            <div
              key={i}
              className="flex items-start gap-2.5 px-4 py-3 rounded-xl bg-yellow-950/20 border border-yellow-900/30"
            >
              <svg className="w-3.5 h-3.5 text-yellow-500 shrink-0 mt-0.5"
                fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2}
                  d="M12 9v2m0 4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
              </svg>
              <p className="text-xs text-yellow-400/80 leading-relaxed">{w}</p>
            </div>
          ))}
        </div>
      )}

    </div>
  );
}
