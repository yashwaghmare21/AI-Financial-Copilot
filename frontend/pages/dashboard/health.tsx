/**
 * pages/dashboard/health.tsx
 * Financial health score — 8-dimension breakdown, roadmap, monthly trend.
 */
import React, { useEffect, useState } from "react";
import DashboardLayout from "@/components/layout/DashboardLayout";
import { Card, SectionHeader, EmptyState, Skeleton, ProgressBar } from "@/components/ui";
import { healthApi } from "@/lib/api";
import { fmtDate, gradeColour, cn } from "@/lib/utils";
import toast from "react-hot-toast";
import {
  RadarChart, Radar, PolarGrid, PolarAngleAxis, ResponsiveContainer,
  LineChart, Line, XAxis, YAxis, Tooltip, CartesianGrid,
} from "recharts";
import { RefreshCw, TrendingUp, TrendingDown, Minus, ChevronRight, Target, Zap } from "lucide-react";

const STATUS_CLASS: Record<string, string> = {
  excellent:"text-brand-400", good:"text-green-400", fair:"text-yellow-400",
  poor:"text-orange-400", critical:"text-red-400",
};
const EFFORT_EMOJI: Record<string, string> = { quick:"⚡", medium:"📅", "long-term":"🎯" };

function DimensionRow({ dim }: { dim: any }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="border-b border-surface-border/50 last:border-0">
      <button onClick={() => setOpen(p => !p)} className="w-full flex items-center gap-3 py-3 hover:bg-surface-hover/30 transition-colors rounded-lg px-2 text-left">
        {/* Bar */}
        <div className="flex-1 min-w-0">
          <div className="flex items-center justify-between mb-1.5">
            <span className="text-xs font-medium text-slate-300">{dim.name}</span>
            <div className="flex items-center gap-2">
              <span className="text-2xs font-bold" style={{ color: gradeColour(dim.grade) }}>{dim.grade}</span>
              <span className={cn("text-2xs capitalize", STATUS_CLASS[dim.status])}>{dim.status}</span>
              <span className="text-2xs text-slate-500 num">{dim.raw_score}/{dim.max_score}</span>
            </div>
          </div>
          <ProgressBar value={dim.raw_score} max={dim.max_score} colour={gradeColour(dim.grade)} height="h-1.5" />
        </div>
        <span className="text-2xs text-slate-500 shrink-0 w-16 text-right">{dim.value_label}</span>
        <ChevronRight size={13} className={cn("text-slate-600 transition-transform shrink-0", open && "rotate-90")} />
      </button>

      {open && dim.signals?.length > 0 && (
        <div className="px-2 pb-3 space-y-1">
          {dim.signals.map((s: string, i: number) => (
            <p key={i} className="text-2xs text-slate-500 leading-relaxed">• {s}</p>
          ))}
          {dim.benchmark !== null && (
            <p className="text-2xs text-slate-600 mt-1">Benchmark: {(dim.benchmark * 100)?.toFixed(0)}%</p>
          )}
        </div>
      )}
    </div>
  );
}

export default function HealthPage() {
  const [report,   setReport]   = useState<any>(null);
  const [loading,  setLoading]  = useState(true);

  const fetchReport = async () => {
    setLoading(true);
    try {
      const res = await healthApi.score();
      setReport(res);
    } catch { toast.error("Failed to load health score"); }
    finally { setLoading(false); }
  };

  useEffect(() => { fetchReport(); }, []);

  const dims    = report?.dimensions ?? [];
  const actions = report?.improvement_actions ?? [];
  const trend   = report?.monthly_trend ?? [];

  // Radar data
  const radarData = dims.map((d: any) => ({
    subject: d.name.split(" ")[0],
    score:   Math.round(d.ratio * 100),
    full:    100,
  }));

  return (
    <DashboardLayout>
      <div className="flex items-center justify-between mb-4">
        <SectionHeader title="Health Score" subtitle="8-dimension financial analysis" />
        <button onClick={fetchReport} disabled={loading} className="btn-ghost btn-sm">
          <RefreshCw size={13} className={cn(loading && "animate-spin")} />
        </button>
      </div>

      {loading ? (
        <div className="grid lg:grid-cols-2 gap-4">
          {[...Array(4)].map((_,i) => <Skeleton key={i} className="h-48 rounded-xl" />)}
        </div>
      ) : report ? (
        <>
          {/* Score hero */}
          <div className="grid lg:grid-cols-3 gap-4 mb-4">
            {/* Score ring */}
            <Card className="flex flex-col items-center justify-center py-8">
              <div className="relative w-32 h-32 mb-4">
                <svg viewBox="0 0 120 120" className="w-full h-full -rotate-90">
                  <circle cx="60" cy="60" r="50" fill="none" stroke="#2a3a54" strokeWidth="10" />
                  <circle cx="60" cy="60" r="50" fill="none"
                    stroke={gradeColour(report.grade)} strokeWidth="10" strokeLinecap="round"
                    strokeDasharray={`${2 * Math.PI * 50}`}
                    strokeDashoffset={`${2 * Math.PI * 50 * (1 - report.score / 100)}`}
                    className="transition-all duration-1000"
                  />
                </svg>
                <div className="absolute inset-0 flex flex-col items-center justify-center">
                  <span className="font-display font-bold text-4xl text-slate-100">{report.score}</span>
                  <span className="font-bold text-lg mt-1" style={{ color: gradeColour(report.grade) }}>{report.grade}</span>
                </div>
              </div>
              <p className="text-sm font-medium text-slate-200 capitalize">{report.status}</p>
              <p className="text-xs text-slate-500 mt-1">Top {100 - report.percentile}% · {report.months_of_data} months data</p>
              <div className="flex items-center gap-2 mt-2 text-xs text-slate-500">
                <span>Strongest: <span className="text-brand-400">{report.strongest?.replace(/_/g," ")}</span></span>
                <span>·</span>
                <span>Weakest: <span className="text-orange-400">{report.weakest?.replace(/_/g," ")}</span></span>
              </div>
            </Card>

            {/* Radar */}
            <Card className="lg:col-span-2">
              <SectionHeader title="Dimension Radar" className="mb-3" />
              <ResponsiveContainer width="100%" height={220}>
                <RadarChart data={radarData} cx="50%" cy="50%" outerRadius={80}>
                  <PolarGrid stroke="#2a3a54" />
                  <PolarAngleAxis dataKey="subject" tick={{ fill:"#64748b", fontSize:10 }} />
                  <Radar name="Score" dataKey="score" stroke="#22c55e" fill="#22c55e" fillOpacity={0.15} strokeWidth={2} dot={{ r:3, fill:"#22c55e" }} />
                  <Radar name="Benchmark" dataKey="full" stroke="#3b82f620" fill="transparent" strokeWidth={1} strokeDasharray="4 4" />
                  <Tooltip formatter={(v: any) => `${v}%`} />
                </RadarChart>
              </ResponsiveContainer>
            </Card>
          </div>

          <div className="grid lg:grid-cols-2 gap-4 mb-4">
            {/* Dimension breakdown */}
            <Card>
              <SectionHeader title="Dimension Breakdown" subtitle="Click to expand signals" className="mb-2" />
              <div>{dims.map((d: any) => <DimensionRow key={d.key} dim={d} />)}</div>
            </Card>

            {/* Improvement roadmap */}
            <Card>
              <SectionHeader title="Improvement Roadmap" subtitle="Sorted by impact" className="mb-3" />
              {actions.length > 0 ? (
                <div className="space-y-3">
                  {actions.map((a: any) => (
                    <div key={a.priority} className="p-3 rounded-xl bg-surface-hover border border-surface-border">
                      <div className="flex items-start justify-between gap-2 mb-1.5">
                        <div className="flex items-center gap-2">
                          <span className="text-lg">{a.icon}</span>
                          <p className="text-xs font-semibold text-slate-200">{a.title}</p>
                        </div>
                        <div className="flex items-center gap-1.5 shrink-0">
                          <span className="badge badge-green text-2xs">+{a.potential_gain.toFixed(1)} pts</span>
                          <span className={cn("badge text-2xs", EFFORT_EMOJI[a.effort] ? "badge-muted" : "badge-muted")}>
                            {EFFORT_EMOJI[a.effort] ?? "📌"} {a.effort}
                          </span>
                        </div>
                      </div>
                      <p className="text-2xs text-slate-500 leading-relaxed">{a.description}</p>
                    </div>
                  ))}
                </div>
              ) : (
                <EmptyState icon={<Target size={24} />} title="No actions needed" description="All dimensions are performing well." className="py-6" />
              )}
            </Card>
          </div>

          {/* Monthly trend */}
          {trend.length > 1 && (
            <Card padding="none">
              <div className="px-5 pt-5 pb-3">
                <SectionHeader title="Health Score Trend" subtitle={`${trend.length} months`} />
              </div>
              <div className="px-2 pb-4">
                <ResponsiveContainer width="100%" height={180}>
                  <LineChart data={trend}>
                    <CartesianGrid stroke="#2a3a54" strokeDasharray="3 3" vertical={false} />
                    <XAxis dataKey="label" tick={{ fill:"#64748b", fontSize:11 }} axisLine={false} tickLine={false} />
                    <YAxis domain={[0,100]} tick={{ fill:"#64748b", fontSize:11 }} axisLine={false} tickLine={false} />
                    <Tooltip formatter={(v: any, n: string) => [n === "Savings Rate %" ? `${v}%` : v, n]} />
                    <Line dataKey="score" name="Health Score" stroke="#22c55e" strokeWidth={2} dot={{ r:3, fill:"#22c55e" }} />
                    <Line dataKey="savings_rate" name="Savings Rate %" stroke="#3b82f6" strokeWidth={1.5} dot={false} strokeDasharray="4 4" />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </Card>
          )}
        </>
      ) : (
        <EmptyState icon={<Target size={32} />}
          title="No health score data"
          description="Upload transactions to calculate your financial health score."
          className="py-20" />
      )}
    </DashboardLayout>
  );
}
