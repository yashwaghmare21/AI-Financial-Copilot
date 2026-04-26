/**
 * pages/dashboard/fraud.tsx
 * Fraud detection dashboard — risk distribution, flagged transactions, signal breakdown.
 */
import React, { useEffect, useState } from "react";
import DashboardLayout from "@/components/layout/DashboardLayout";
import { Card, SectionHeader, EmptyState, StatTile, Skeleton } from "@/components/ui";
import { fraudApi } from "@/lib/api";
import { fmtCurrency, fmtDate, cn } from "@/lib/utils";
import toast from "react-hot-toast";
import { PieChart, Pie, Cell, BarChart, Bar, ResponsiveContainer, XAxis, YAxis, Tooltip, CartesianGrid } from "recharts";
import { Shield, ShieldAlert, RefreshCw, AlertTriangle, CheckCircle, ChevronDown, ChevronUp, Eye } from "lucide-react";

const RISK_COLOURS: Record<string, string> = {
  critical:"#7f1d1d", high:"#ef4444", medium:"#f97316", low:"#eab308", none:"#22c55e",
};
const RISK_BG: Record<string, string> = {
  critical:"bg-red-900/30 border-red-700/30 text-red-300",
  high:    "bg-red-500/10 border-red-500/20 text-red-400",
  medium:  "bg-orange-500/10 border-orange-500/20 text-orange-400",
  low:     "bg-yellow-500/10 border-yellow-500/20 text-yellow-400",
  none:    "bg-brand-500/10 border-brand-500/20 text-brand-400",
};

function FraudRow({ result, expanded, onToggle }: { result: any; expanded: boolean; onToggle: () => void }) {
  const cls = RISK_BG[result.risk_level] ?? RISK_BG.none;
  return (
    <div className={cn("rounded-xl border p-4 transition-all", cls.split(" ").slice(0,2).join(" "))}>
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <div className={cn("w-8 h-8 rounded-lg flex items-center justify-center text-sm shrink-0",
            result.risk_level === "none" ? "bg-brand-500/10" : "bg-red-500/10")}>
            {result.risk_level === "none" ? <CheckCircle size={15} className="text-brand-400" /> : <ShieldAlert size={15} className="text-red-400" />}
          </div>
          <div>
            <p className="text-sm font-medium text-slate-200">{result.merchant ?? "Unknown merchant"}</p>
            <p className="text-xs text-slate-500 mt-0.5">{result.date} · {fmtCurrency(result.amount,"INR")}</p>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <div className="text-right">
            <p className={cn("text-sm font-bold num", result.composite_score >= 0.6 ? "text-red-400" : result.composite_score >= 0.4 ? "text-orange-400" : "text-brand-400")}>
              {(result.composite_score * 100).toFixed(0)}%
            </p>
            <p className="text-2xs text-slate-500 capitalize">{result.risk_level}</p>
          </div>
          <button onClick={onToggle} className="btn-ghost btn-icon">
            {expanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
          </button>
        </div>
      </div>

      {expanded && (
        <div className="mt-3 pt-3 border-t border-surface-border/50 space-y-2">
          <p className="text-xs font-medium text-slate-300">Primary: {result.primary_reason}</p>
          {result.triggered_signals?.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {result.triggered_signals.map((s: string) => (
                <span key={s} className="badge badge-red text-2xs">{s.replace(/_/g," ")}</span>
              ))}
            </div>
          )}
          {result.all_evidence?.slice(1).map((e: string, i: number) => (
            <p key={i} className="text-2xs text-slate-500 leading-relaxed">• {e}</p>
          ))}
          <div className="flex gap-2 text-2xs text-slate-600 mt-2">
            <span>Rule: {(result.rule_score*100).toFixed(0)}%</span>
            {result.ml_available && <span>ML: {(result.ml_score*100).toFixed(0)}%</span>}
            <span>Confidence: {(result.confidence*100).toFixed(0)}%</span>
          </div>
        </div>
      )}
    </div>
  );
}

export default function FraudPage() {
  const [data,      setData]     = useState<any>(null);
  const [loading,   setLoading]  = useState(true);
  const [scanning,  setScanning] = useState(false);
  const [expanded,  setExpanded] = useState<Record<number,boolean>>({});
  const [minRisk,   setMinRisk]  = useState("medium");

  const fetchScan = async (risk = minRisk) => {
    setLoading(true);
    try {
      const res = await fraudApi.scan(risk);
      setData(res);
    } catch { toast.error("Fraud scan failed"); }
    finally { setLoading(false); }
  };

  const scanAll = async () => {
    setScanning(true);
    try {
      const res: any = await fraudApi.scanAll();
      toast.success(res.message ?? "Scan complete");
      fetchScan();
    } catch { toast.error("Full scan failed"); }
    finally { setScanning(false); }
  };

  useEffect(() => { fetchScan(); }, []);

  const portfolio = data?.portfolio ?? {};
  const results   = data?.results   ?? [];
  const charts    = data?.charts    ?? {};
  const topFlagged = data?.top_flagged ?? [];

  // Donut data
  const donutData = [
    { name:"Critical", value: portfolio.critical_count ?? 0, color: RISK_COLOURS.critical },
    { name:"High",     value: portfolio.high_count     ?? 0, color: RISK_COLOURS.high },
    { name:"Medium",   value: portfolio.medium_count   ?? 0, color: RISK_COLOURS.medium },
    { name:"Low",      value: portfolio.low_count      ?? 0, color: RISK_COLOURS.low },
    { name:"None",     value: (portfolio.total_scored ?? 0) - (portfolio.flagged_count ?? 0) - (portfolio.medium_count ?? 0), color: RISK_COLOURS.none },
  ].filter(d => d.value > 0);

  return (
    <DashboardLayout>
      {/* Header */}
      <div className="flex items-center justify-between mb-4">
        <div>
          <SectionHeader title="Fraud Detection" />
          {portfolio.risk_summary && (
            <p className="text-xs text-slate-500 mt-0.5">{portfolio.risk_summary}</p>
          )}
        </div>
        <div className="flex items-center gap-2">
          <select className="input-base text-xs w-36" value={minRisk} onChange={e => { setMinRisk(e.target.value); fetchScan(e.target.value); }}>
            <option value="none">Show all</option>
            <option value="low">Low+</option>
            <option value="medium">Medium+</option>
            <option value="high">High+</option>
          </select>
          <button onClick={scanAll} disabled={scanning} className="btn-secondary btn-sm">
            <Shield size={13} className={cn(scanning && "animate-pulse")} />
            {scanning ? "Scanning…" : "Scan all"}
          </button>
          <button onClick={() => fetchScan()} disabled={loading} className="btn-ghost btn-sm">
            <RefreshCw size={13} className={cn(loading && "animate-spin")} />
          </button>
        </div>
      </div>

      {/* KPIs */}
      {loading ? (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-4">
          {[...Array(4)].map((_,i) => <div key={i} className="card p-5 space-y-2"><Skeleton className="h-3 w-20 rounded" /><Skeleton className="h-7 w-28 rounded" /></div>)}
        </div>
      ) : (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-4">
          <StatTile label="Total Scored"   value={(portfolio.total_scored ?? 0).toString()}  icon={<Eye size={15} className="text-slate-400" />} />
          <StatTile label="Flagged"        value={(portfolio.flagged_count ?? 0).toString()} icon={<AlertTriangle size={15} className="text-orange-400" />} accent="bg-orange-500/10" />
          <StatTile label="Critical Risk"  value={(portfolio.critical_count ?? 0).toString()} icon={<ShieldAlert size={15} className="text-red-400" />} accent="bg-red-500/10" />
          <StatTile label="Flagged Amount" value={fmtCurrency(portfolio.flagged_amount ?? 0,"INR",true)} icon={<ShieldAlert size={15} className="text-orange-400" />} />
        </div>
      )}

      <div className="grid lg:grid-cols-3 gap-4 mb-4">
        {/* Risk donut */}
        <Card padding="none">
          <div className="px-5 pt-5 pb-3">
            <SectionHeader title="Risk Distribution" />
          </div>
          {donutData.length > 0 ? (
            <>
              <ResponsiveContainer width="100%" height={160}>
                <PieChart>
                  <Pie data={donutData} dataKey="value" cx="50%" cy="50%" innerRadius={46} outerRadius={66} paddingAngle={2} strokeWidth={0}>
                    {donutData.map((d, i) => <Cell key={i} fill={d.color} />)}
                  </Pie>
                  <Tooltip />
                </PieChart>
              </ResponsiveContainer>
              <div className="px-5 pb-5 space-y-1.5">
                {donutData.map(d => (
                  <div key={d.name} className="flex items-center justify-between text-xs">
                    <div className="flex items-center gap-2"><span className="w-2 h-2 rounded-full" style={{ background: d.color }} /><span className="text-slate-400">{d.name}</span></div>
                    <span className="text-slate-200 num font-medium">{d.value}</span>
                  </div>
                ))}
              </div>
            </>
          ) : (
            <EmptyState icon={<Shield size={24} />} title="No scan data" className="py-8" />
          )}
        </Card>

        {/* Signal frequency */}
        <Card className="lg:col-span-2" padding="none">
          <div className="px-5 pt-5 pb-3">
            <SectionHeader title="Signal Triggers" subtitle="Most-fired fraud signals" />
          </div>
          {data?.top_signals?.length > 0 ? (
            <div className="px-2 pb-4">
              <ResponsiveContainer width="100%" height={200}>
                <BarChart data={data.top_signals.slice(0,8).map((s: any) => ({ ...s, signal: s.signal.replace(/_/g," ") }))} layout="vertical" barSize={12}>
                  <CartesianGrid horizontal={false} stroke="#2a3a54" strokeDasharray="3 3" />
                  <XAxis type="number" tick={{ fill:"#64748b", fontSize:10 }} axisLine={false} tickLine={false} />
                  <YAxis dataKey="signal" type="category" tick={{ fill:"#64748b", fontSize:10 }} axisLine={false} tickLine={false} width={120} />
                  <Tooltip />
                  <Bar dataKey="count" name="Count" fill="#ef4444" opacity={0.8} radius={[0,3,3,0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <EmptyState title="No signals data" className="py-8" />
          )}
        </Card>
      </div>

      {/* Flagged transactions */}
      <Card>
        <SectionHeader title={`Flagged Transactions`} subtitle={`Showing ${results.length} results`} className="mb-4" />
        {loading ? (
          <div className="space-y-3">
            {[...Array(5)].map((_,i) => <Skeleton key={i} className="h-16 rounded-xl" />)}
          </div>
        ) : results.length > 0 ? (
          <div className="space-y-2">
            {results.map((r: any, i: number) => (
              <FraudRow key={r.transaction_id ?? i} result={r}
                expanded={!!expanded[i]}
                onToggle={() => setExpanded(p => ({ ...p, [i]: !p[i] }))} />
            ))}
          </div>
        ) : (
          <EmptyState icon={<CheckCircle size={28} className="text-brand-400" />}
            title="No transactions match this risk filter"
            description={portfolio.total_scored ? `All ${portfolio.total_scored} transactions scored below the selected risk level.` : "Upload transactions and run a scan to check for fraud."}
            className="py-10" />
        )}
      </Card>

      {/* Recommendations */}
      {portfolio.recommendations?.length > 0 && (
        <Card className="mt-4">
          <SectionHeader title="Recommendations" className="mb-3" />
          <div className="grid md:grid-cols-2 gap-2">
            {portfolio.recommendations.map((r: string, i: number) => (
              <div key={i} className="flex items-start gap-2 p-3 rounded-lg bg-surface-hover text-xs text-slate-400">
                <span className="text-brand-400 shrink-0">•</span> {r}
              </div>
            ))}
          </div>
        </Card>
      )}
    </DashboardLayout>
  );
}
