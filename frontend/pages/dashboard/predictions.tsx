/**
 * pages/dashboard/predictions.tsx
 * ML balance + spending forecast with CI bands, anomalies, and risk days.
 */
import React, { useEffect, useState } from "react";
import DashboardLayout from "@/components/layout/DashboardLayout";
import { Card, SectionHeader, EmptyState, StatTile, Skeleton } from "@/components/ui";
import { predictionApi } from "@/lib/api";
import { fmtCurrency, fmtDate, cn } from "@/lib/utils";
import toast from "react-hot-toast";
import {
  AreaChart, Area, BarChart, Bar, ResponsiveContainer,
  XAxis, YAxis, Tooltip, CartesianGrid, ReferenceLine, Cell,
} from "recharts";
import { RefreshCw, TrendingUp, TrendingDown, Minus, AlertTriangle,
         Activity, Zap, Calendar, ChevronDown } from "lucide-react";

const ChartTip = ({ active, payload, label }: any) => {
  if (!active || !payload?.length) return null;
  return (
    <div className="bg-surface-card border border-surface-border rounded-xl px-3 py-2 shadow-card-lg text-xs">
      <p className="text-slate-400 mb-1">{label}</p>
      {payload.map((p: any, i: number) => p.value !== undefined && (
        <div key={i} className="flex items-center gap-2">
          <span className="w-2 h-2 rounded-full" style={{ background: p.color }} />
          <span className="text-slate-300">{p.name}:</span>
          <span className="text-slate-100 font-medium num">{fmtCurrency(p.value,"INR",true)}</span>
        </div>
      ))}
    </div>
  );
};

const TrendIcon = ({ dir }: { dir: string }) => {
  if (dir === "increasing") return <TrendingUp size={14} className="text-brand-400" />;
  if (dir === "decreasing") return <TrendingDown size={14} className="text-red-400" />;
  return <Minus size={14} className="text-slate-500" />;
};

export default function PredictionsPage() {
  const [data,      setData]      = useState<any>(null);
  const [horizon,   setHorizon]   = useState(30);
  const [loading,   setLoading]   = useState(true);
  const [rerunning, setRerunning] = useState(false);

  const fetch = async (h = horizon, force = false) => {
    setLoading(true);
    try {
      const res = await predictionApi.latest(h, force);
      setData(res);
    } catch { toast.error("Failed to load predictions"); }
    finally { setLoading(false); }
  };

  const rerun = async () => {
    setRerunning(true);
    try {
      const res = await predictionApi.run(horizon);
      setData(res);
      toast.success("Fresh forecast generated");
    } catch { toast.error("Forecast failed"); }
    finally { setRerunning(false); }
  };

  useEffect(() => { fetch(); }, [horizon]);

  const bal    = data?.balance_forecast;
  const spend  = data?.spending_forecast;
  const stats  = data?.training_stats;
  const risks  = data?.risk_days ?? [];
  const anoms  = data?.anomalies ?? [];
  const charts = data?.charts ?? {};

  // Prepare chart data from forecast points
  const balPoints = bal?.points?.map((p: any) => ({
    date:   p.date?.slice(5),          // "MM-DD"
    yhat:   p.predicted_balance,
    lower:  p.lower_bound,
    upper:  p.upper_bound,
  })) ?? [];

  const spendPoints = spend?.points?.map((p: any) => ({
    date:    p.date?.slice(5),
    predicted: p.predicted,
    upper:   p.upper_bound,
  })) ?? [];

  return (
    <DashboardLayout>
      {/* Header */}
      <div className="flex items-center justify-between mb-4">
        <div>
          <SectionHeader title="Balance Predictions" />
          {data && (
            <p className="text-xs text-slate-500 mt-0.5">
              {data.model_used === "prophet" ? "🔮 Prophet model" : "📈 Linear trend"}
              {" · "}{stats?.data_quality} data quality
              {" · "}{stats?.n_records} training records
              {data.from_cache && " · cached"}
            </p>
          )}
        </div>
        <div className="flex items-center gap-2">
          {/* Horizon selector */}
          <div className="relative">
            <select
              value={horizon}
              onChange={e => setHorizon(Number(e.target.value))}
              className="input-base pr-8 appearance-none text-xs"
            >
              <option value={7}>7 days</option>
              <option value={14}>14 days</option>
              <option value={30}>30 days</option>
              <option value={60}>60 days</option>
              <option value={90}>90 days</option>
            </select>
            <ChevronDown size={12} className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none" />
          </div>
          <button onClick={rerun} disabled={rerunning} className="btn-secondary btn-sm">
            <Zap size={13} className={cn(rerunning && "animate-pulse")} />
            {rerunning ? "Running…" : "Rerun"}
          </button>
          <button onClick={() => fetch(horizon, true)} disabled={loading} className="btn-ghost btn-sm">
            <RefreshCw size={13} className={cn(loading && "animate-spin")} />
          </button>
        </div>
      </div>

      {/* Warnings */}
      {data?.warnings?.map((w: string, i: number) => (
        <div key={i} className="mb-3 p-3 rounded-lg bg-yellow-500/10 border border-yellow-500/20 text-xs text-yellow-400 flex items-start gap-2">
          <AlertTriangle size={13} className="shrink-0 mt-0.5" />
          <span>{w}</span>
        </div>
      ))}

      {/* KPIs */}
      {loading ? (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-4">
          {[...Array(4)].map((_,i) => <div key={i} className="card p-5 space-y-2"><Skeleton className="h-3 w-20 rounded" /><Skeleton className="h-7 w-28 rounded" /></div>)}
        </div>
      ) : bal && (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-4">
          <StatTile label="Current Balance" value={fmtCurrency(bal.last_known_value ?? 0,"INR",true)} />
          <StatTile label={`Balance in ${horizon}d`} value={fmtCurrency(bal.predicted_end ?? 0,"INR",true)} />
          <StatTile label="Avg Daily Spend" value={fmtCurrency(spend?.avg_daily_forecast ?? 0,"INR",true)} />
          <StatTile label="Total Forecast Spend" value={fmtCurrency(spend?.total_forecast_spend ?? 0,"INR",true)} />
        </div>
      )}

      <div className="grid lg:grid-cols-2 gap-4 mb-4">
        {/* Balance chart */}
        <Card padding="none">
          <div className="px-5 pt-5 pb-3 flex items-center gap-2">
            <SectionHeader title="Balance Forecast" />
            {bal && <div className="ml-auto flex items-center gap-1"><TrendIcon dir={bal.trend_direction} /><span className="text-xs text-slate-500 capitalize">{bal.trend_direction}</span></div>}
          </div>
          {loading ? <Skeleton className="mx-5 mb-5 h-48 rounded-lg" /> : balPoints.length > 0 ? (
            <div className="px-2 pb-4">
              <ResponsiveContainer width="100%" height={200}>
                <AreaChart data={balPoints}>
                  <defs>
                    <linearGradient id="balGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%"  stopColor="#22c55e" stopOpacity={0.2} />
                      <stop offset="95%" stopColor="#22c55e" stopOpacity={0} />
                    </linearGradient>
                    <linearGradient id="ciGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%"  stopColor="#22c55e" stopOpacity={0.06} />
                      <stop offset="95%" stopColor="#22c55e" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid stroke="#2a3a54" strokeDasharray="3 3" vertical={false} />
                  <XAxis dataKey="date" tick={{ fill:"#64748b", fontSize:10 }} axisLine={false} tickLine={false} interval="preserveStartEnd" />
                  <YAxis tick={{ fill:"#64748b", fontSize:10 }} axisLine={false} tickLine={false} tickFormatter={v => fmtCurrency(v,"INR",true)} />
                  <Tooltip content={<ChartTip />} />
                  <ReferenceLine y={0} stroke="#ef4444" strokeDasharray="4 4" opacity={0.5} />
                  <Area dataKey="upper" stroke="transparent" fill="url(#ciGrad)" name="Upper bound" />
                  <Area dataKey="yhat" stroke="#22c55e" strokeWidth={2} fill="url(#balGrad)" name="Balance" dot={false} />
                  <Area dataKey="lower" stroke="transparent" fill="transparent" name="Lower bound" />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          ) : <EmptyState title="No forecast data" description="Run a fresh forecast to see predictions." className="py-10" />}
        </Card>

        {/* Spending chart */}
        <Card padding="none">
          <div className="px-5 pt-5 pb-3 flex items-center gap-2">
            <SectionHeader title="Predicted Daily Spend" />
            {spend && <div className="ml-auto flex items-center gap-1"><TrendIcon dir={spend.trend_direction} /><span className="text-xs text-slate-500 capitalize">{spend.trend_direction}</span></div>}
          </div>
          {loading ? <Skeleton className="mx-5 mb-5 h-48 rounded-lg" /> : spendPoints.length > 0 ? (
            <div className="px-2 pb-4">
              <ResponsiveContainer width="100%" height={200}>
                <BarChart data={spendPoints} barSize={8}>
                  <CartesianGrid stroke="#2a3a54" strokeDasharray="3 3" vertical={false} />
                  <XAxis dataKey="date" tick={{ fill:"#64748b", fontSize:10 }} axisLine={false} tickLine={false} interval="preserveStartEnd" />
                  <YAxis tick={{ fill:"#64748b", fontSize:10 }} axisLine={false} tickLine={false} tickFormatter={v => fmtCurrency(v,"INR",true)} />
                  <Tooltip content={<ChartTip />} />
                  {spend?.avg_daily_forecast && (
                    <ReferenceLine y={spend.avg_daily_forecast} stroke="#3b82f6" strokeDasharray="4 4" opacity={0.6} label={{ value:"avg", fill:"#3b82f6", fontSize:9 }} />
                  )}
                  <Bar dataKey="predicted" name="Predicted" radius={[3,3,0,0]}>
                    {spendPoints.map((p: any, i: number) => {
                      const isRisk = risks.some((r: any) => r.date === data?.spending_forecast?.points[i]?.date);
                      return <Cell key={i} fill={isRisk ? "#f97316" : "#ef4444"} opacity={0.8} />;
                    })}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : <EmptyState title="No spending forecast" className="py-10" />}
        </Card>
      </div>

      <div className="grid lg:grid-cols-2 gap-4">
        {/* Risk days */}
        <Card>
          <SectionHeader title="Risk Days" subtitle={`${risks.length} elevated-spend days`} className="mb-3" />
          {risks.length > 0 ? (
            <div className="space-y-2">
              {risks.slice(0, 8).map((r: any, i: number) => (
                <div key={i} className={cn("p-3 rounded-lg flex items-start justify-between gap-3",
                  r.risk_level === "high" ? "bg-red-500/10 border border-red-500/20" : "bg-orange-500/10 border border-orange-500/20")}>
                  <div>
                    <p className="text-xs font-medium text-slate-200 flex items-center gap-1.5">
                      <Calendar size={11} />{r.date}
                      <span className={cn("badge text-2xs ml-1", r.risk_level === "high" ? "badge-red" : "badge-orange")}>{r.risk_level}</span>
                    </p>
                    <p className="text-2xs text-slate-500 mt-0.5">{r.reason}</p>
                  </div>
                  <div className="text-right shrink-0">
                    <p className="text-sm font-medium text-slate-200 num">{fmtCurrency(r.predicted,"INR",true)}</p>
                    <p className="text-2xs text-slate-500">predicted</p>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState icon={<Activity size={22} />} title="No risk days detected" description="Your spending looks predictable for this period." className="py-6" />
          )}
        </Card>

        {/* Historical anomalies */}
        <Card>
          <SectionHeader title="Spending Anomalies" subtitle="Historical unusual transactions" className="mb-3" />
          {anoms.length > 0 ? (
            <div className="space-y-2">
              {anoms.slice(0, 8).map((a: any, i: number) => (
                <div key={i} className={cn("p-3 rounded-lg flex items-start justify-between gap-3",
                  a.severity === "severe" ? "bg-red-500/10 border border-red-500/20" :
                  a.severity === "moderate" ? "bg-orange-500/10 border border-orange-500/20" :
                  "bg-yellow-500/10 border border-yellow-500/20")}>
                  <div>
                    <p className="text-xs font-medium text-slate-200 flex items-center gap-1.5">
                      {a.direction === "spike" ? <TrendingUp size={11} className="text-red-400" /> : <TrendingDown size={11} className="text-blue-400" />}
                      {a.date}
                      <span className="text-slate-500 text-2xs ml-1">z={a.z_score?.toFixed(1)}</span>
                    </p>
                    <p className="text-2xs text-slate-500 mt-0.5 line-clamp-2">{a.description}</p>
                  </div>
                  <div className="text-right shrink-0">
                    <p className="text-sm font-medium text-slate-200 num">{fmtCurrency(a.actual,"INR",true)}</p>
                    <p className="text-2xs text-slate-500">actual</p>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState icon={<Activity size={22} />} title="No anomalies found" description="Your spending history looks consistent." className="py-6" />
          )}
        </Card>
      </div>
    </DashboardLayout>
  );
}
