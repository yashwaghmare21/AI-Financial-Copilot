/**
 * pages/dashboard/index.tsx — Main overview dashboard.
 */
import React, { useEffect, useState } from "react";
import DashboardLayout from "@/components/layout/DashboardLayout";
import { Card, StatTile, SectionHeader, SkeletonCard, EmptyState, ProgressBar } from "@/components/ui";
import { analyticsApi, healthApi, insightApi, predictionApi } from "@/lib/api";
import { fmtCurrency, fmtPct, categoryColour, categoryIcon, gradeColour, cn } from "@/lib/utils";
import {
  BarChart, Bar, PieChart, Pie, Cell, ResponsiveContainer,
  XAxis, YAxis, Tooltip, CartesianGrid, Legend,
} from "recharts";
import { RefreshCw, Upload, TrendingUp, ShieldCheck, Lightbulb,
         Wallet, Target, Activity, ArrowUpRight } from "lucide-react";
import Link from "next/link";

const ChartTip = ({ active, payload, label }: any) => {
  if (!active || !payload?.length) return null;
  return (
    <div className="bg-surface-card border border-surface-border rounded-xl px-3 py-2 shadow-card-lg text-xs">
      <p className="text-slate-400 mb-1">{label}</p>
      {payload.map((p: any) => (
        <div key={p.dataKey} className="flex items-center gap-2">
          <span className="w-2 h-2 rounded-full" style={{ background: p.color }} />
          <span className="text-slate-300">{p.name}:</span>
          <span className="text-slate-100 font-medium num">{fmtCurrency(p.value, "INR", true)}</span>
        </div>
      ))}
    </div>
  );
};

export default function DashboardPage() {
  const [analytics,   setAnalytics]   = useState<any>(null);
  const [health,      setHealth]      = useState<any>(null);
  const [insights,    setInsights]    = useState<any>(null);
  const [predictions, setPredictions] = useState<any>(null);
  const [loading,     setLoading]     = useState(true);
  const [refreshing,  setRefreshing]  = useState(false);

  const fetchAll = async (quiet = false) => {
    if (!quiet) setLoading(true); else setRefreshing(true);
    try {
      const [a, h, i, p] = await Promise.allSettled([
        analyticsApi.summary({ include_charts: false }),
        healthApi.summary(),
        insightApi.generate(5),
        predictionApi.latest(30),
      ]);
      if (a.status === "fulfilled") setAnalytics(a.value);
      if (h.status === "fulfilled") setHealth(h.value);
      if (i.status === "fulfilled") setInsights(i.value);
      if (p.status === "fulfilled") setPredictions(p.value);
    } finally { setLoading(false); setRefreshing(false); }
  };

  useEffect(() => { fetchAll(); }, []);

  const summary   = analytics?.summary ?? {};
  const monthly   = analytics?.monthly ?? [];
  const cats      = Object.values(analytics?.categories ?? {}) as any[];
  const merchants = analytics?.merchants?.slice(0, 5) ?? [];
  const cmp       = analytics?.comparison;

  if (loading) {
    return (
      <DashboardLayout>
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
          {Array.from({length:4}).map((_,i) => <SkeletonCard key={i} lines={3} />)}
        </div>
        <div className="grid lg:grid-cols-3 gap-4">
          {Array.from({length:3}).map((_,i) => <SkeletonCard key={i} lines={6} />)}
        </div>
      </DashboardLayout>
    );
  }

  return (
    <DashboardLayout>
      {/* Header */}
      <div className="flex items-center justify-between mb-6 animate-fade-in">
        <div>
          <h1 className="font-display font-bold text-2xl text-slate-100">Financial Overview</h1>
          <p className="text-slate-500 text-sm mt-0.5">
            {analytics?.date_range?.from?.slice(0,7) ?? "—"} to {analytics?.date_range?.to?.slice(0,7) ?? "—"}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Link href="/dashboard/transactions" className="btn-secondary btn-sm">
            <Upload size={13} /> Upload CSV
          </Link>
          <button onClick={() => fetchAll(true)} className="btn-ghost btn-sm" disabled={refreshing}>
            <RefreshCw size={13} className={cn(refreshing && "animate-spin")} />
          </button>
        </div>
      </div>

      {/* KPI row */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
        {[
          { label: "Total Spent",  value: fmtCurrency(summary.total_spent  ?? 0, "INR", true), icon: <Wallet size={16} className="text-red-400" />,    accent: "bg-red-500/10",    delta: cmp?.total_spent },
          { label: "Total Income", value: fmtCurrency(summary.total_income ?? 0, "INR", true), icon: <ArrowUpRight size={16} className="text-brand-400" />, accent: "bg-brand-500/10", delta: cmp?.total_income },
          { label: "Net Balance",  value: fmtCurrency(summary.net_balance  ?? 0, "INR", true), icon: <Activity size={16} className="text-blue-400" />,  accent: "bg-blue-500/10" },
          { label: "Savings Rate", value: fmtPct((summary.savings_rate_pct ?? 0) / 100),       icon: <Target size={16} className="text-purple-400" />,  accent: "bg-purple-500/10" },
        ].map((s) => (
          <StatTile key={s.label} label={s.label} value={s.value} icon={s.icon} accent={s.accent}
            delta={s.delta ? { value: s.delta.pct_change, label: "vs prior", higher_is_better: s.label !== "Total Spent" } : undefined}
          />
        ))}
      </div>

      {/* Main grid */}
      <div className="grid lg:grid-cols-3 gap-4 mb-4">
        {/* Monthly chart */}
        <Card className="lg:col-span-2" padding="none">
          <div className="px-5 pt-5 pb-3">
            <SectionHeader title="Monthly Trends" subtitle={`${monthly.length} months of data`} />
          </div>
          {monthly.length > 0 ? (
            <div className="px-2 pb-4">
              <ResponsiveContainer width="100%" height={220}>
                <BarChart data={monthly} barGap={4} barSize={12}>
                  <CartesianGrid vertical={false} stroke="#2a3a54" strokeDasharray="3 3" />
                  <XAxis dataKey="label" tick={{ fill: "#64748b", fontSize: 11 }} axisLine={false} tickLine={false} />
                  <YAxis tick={{ fill: "#64748b", fontSize: 11 }} axisLine={false} tickLine={false} tickFormatter={v => fmtCurrency(v,"INR",true)} />
                  <Tooltip content={<ChartTip />} cursor={{ fill: "rgba(255,255,255,0.02)" }} />
                  <Legend wrapperStyle={{ fontSize: 11, color: "#64748b" }} />
                  <Bar dataKey="total_income" name="Income"   fill="#22c55e" opacity={0.85} radius={[3,3,0,0]} />
                  <Bar dataKey="total_spent"  name="Spending" fill="#ef4444" opacity={0.85} radius={[3,3,0,0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <EmptyState icon={<TrendingUp size={24} />} title="No monthly data yet" description="Upload transactions to see trends." className="py-12" />
          )}
        </Card>

        {/* Category donut */}
        <Card padding="none">
          <div className="px-5 pt-5 pb-3">
            <SectionHeader title="Spending Mix" subtitle={`${cats.length} categories`} />
          </div>
          {cats.length > 0 ? (
            <>
              <ResponsiveContainer width="100%" height={150}>
                <PieChart>
                  <Pie data={cats} dataKey="total" nameKey="category" cx="50%" cy="50%"
                    innerRadius={46} outerRadius={66} paddingAngle={2} strokeWidth={0}>
                    {cats.map((c: any) => <Cell key={c.category} fill={categoryColour(c.category)} opacity={0.9} />)}
                  </Pie>
                  <Tooltip formatter={(v:any) => fmtCurrency(v,"INR",true)} />
                </PieChart>
              </ResponsiveContainer>
              <div className="px-5 pb-4 space-y-2 max-h-44 overflow-y-auto scrollbar-none">
                {cats.slice(0, 6).map((c: any) => (
                  <div key={c.category} className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="w-2 h-2 rounded-full shrink-0" style={{ background: categoryColour(c.category) }} />
                      <span className="text-xs text-slate-400">{categoryIcon(c.category)} {c.category}</span>
                    </div>
                    <div className="text-right">
                      <p className="text-xs text-slate-200 num">{fmtCurrency(c.total,"INR",true)}</p>
                      <p className="text-2xs text-slate-500">{c.percentage?.toFixed(1)}%</p>
                    </div>
                  </div>
                ))}
              </div>
            </>
          ) : (
            <EmptyState icon={<Wallet size={24} />} title="No spending data" className="py-8" />
          )}
        </Card>
      </div>

      {/* Secondary grid */}
      <div className="grid lg:grid-cols-3 gap-4">
        {/* Health score */}
        <Card>
          <div className="flex items-center justify-between mb-4">
            <SectionHeader title="Health Score" />
            <Link href="/dashboard/health" className="text-xs text-brand-400 hover:text-brand-300">Details →</Link>
          </div>
          {health ? (
            <div className="flex items-center gap-4">
              <div className="relative w-20 h-20 shrink-0">
                <svg viewBox="0 0 80 80" className="w-full h-full -rotate-90">
                  <circle cx="40" cy="40" r="32" fill="none" stroke="#2a3a54" strokeWidth="8" />
                  <circle cx="40" cy="40" r="32" fill="none"
                    stroke={gradeColour(health.grade)} strokeWidth="8" strokeLinecap="round"
                    strokeDasharray={`${2*Math.PI*32}`}
                    strokeDashoffset={`${2*Math.PI*32*(1-(health.score??0)/100)}`}
                    className="transition-all duration-700"
                  />
                </svg>
                <div className="absolute inset-0 flex flex-col items-center justify-center">
                  <span className="font-display font-bold text-xl text-slate-100 leading-none">{health.score}</span>
                  <span className="text-2xs font-bold mt-0.5" style={{ color: gradeColour(health.grade) }}>{health.grade}</span>
                </div>
              </div>
              <div className="space-y-1">
                <p className="text-sm font-medium text-slate-200 capitalize">{health.status}</p>
                <p className="text-xs text-slate-500">Top {100-(health.percentile??50)}% of users</p>
                {health.top_actions?.[0] && (
                  <p className="text-xs text-brand-400 leading-tight">{health.top_actions[0].icon} {health.top_actions[0].title}</p>
                )}
              </div>
            </div>
          ) : (
            <EmptyState icon={<ShieldCheck size={24} />} title="No health data" className="py-4" />
          )}
        </Card>

        {/* Top merchants */}
        <Card>
          <SectionHeader title="Top Merchants" subtitle="By total spend" className="mb-4" />
          {merchants.length > 0 ? (
            <div className="space-y-3">
              {merchants.map((m: any, i: number) => {
                const pct = (m.total / (merchants[0]?.total ?? 1)) * 100;
                return (
                  <div key={m.merchant} className="space-y-1">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <span className="text-2xs text-slate-500 w-4 font-mono">{i+1}</span>
                        <span className="text-xs text-slate-300 truncate max-w-[110px]">{m.merchant}</span>
                      </div>
                      <div className="text-right">
                        <span className="text-xs text-slate-200 num">{fmtCurrency(m.total,"INR",true)}</span>
                        <span className="text-2xs text-slate-500 ml-1">×{m.transaction_count}</span>
                      </div>
                    </div>
                    <ProgressBar value={pct} colour="#3b82f6" height="h-1" />
                  </div>
                );
              })}
            </div>
          ) : (
            <EmptyState icon={<Activity size={24} />} title="No merchant data" className="py-4" />
          )}
        </Card>

        {/* Insights */}
        <Card>
          <div className="flex items-center justify-between mb-4">
            <SectionHeader title="Insights" />
            <Link href="/dashboard/insights" className="text-xs text-brand-400 hover:text-brand-300">All →</Link>
          </div>
          {insights?.insights?.length > 0 ? (
            <div className="space-y-3">
              {insights.insights.slice(0,4).map((ins: any, i: number) => {
                const typeColour: Record<string,string> = {
                  warning:"text-orange-400", positive:"text-brand-400",
                  tip:"text-blue-400", alert:"text-red-400",
                  milestone:"text-yellow-400", neutral:"text-slate-400",
                };
                return (
                  <div key={i} className="flex gap-3">
                    <span className="text-lg leading-none shrink-0 mt-0.5">{ins.icon}</span>
                    <div className="min-w-0">
                      <p className={cn("text-xs font-medium leading-tight", typeColour[ins.insight_type] ?? "text-slate-300")}>{ins.title}</p>
                      <p className="text-2xs text-slate-500 mt-0.5 leading-relaxed line-clamp-2">{ins.message}</p>
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            <EmptyState icon={<Lightbulb size={24} />} title="Generating insights…" description="Add transactions to unlock advice." className="py-4" />
          )}
        </Card>
      </div>

      {/* Prediction strip */}
      {predictions?.balance_forecast && (
        <Card className="mt-4" padding="sm">
          <div className="flex items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <div className="w-8 h-8 rounded-lg bg-blue-500/15 border border-blue-500/20 flex items-center justify-center">
                <TrendingUp size={15} className="text-blue-400" />
              </div>
              <div>
                <p className="text-sm font-medium text-slate-200">30-Day Forecast</p>
                <p className="text-xs text-slate-500">
                  Predicted balance: {fmtCurrency(predictions.balance_forecast.predicted_end ?? 0,"INR",true)}
                  &nbsp;·&nbsp;{predictions.balance_forecast.trend_direction} trend
                  &nbsp;·&nbsp;{predictions.model_used}
                </p>
              </div>
            </div>
            <Link href="/dashboard/predictions" className="btn-ghost btn-sm shrink-0">View →</Link>
          </div>
        </Card>
      )}
    </DashboardLayout>
  );
}
