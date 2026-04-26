/**
 * pages/dashboard/insights.tsx
 * Personalised financial insights with filtering and persist-to-DB option.
 */
import React, { useEffect, useState } from "react";
import DashboardLayout from "@/components/layout/DashboardLayout";
import { Card, SectionHeader, EmptyState, Skeleton } from "@/components/ui";
import { insightApi } from "@/lib/api";
import { cn } from "@/lib/utils";
import toast from "react-hot-toast";
import { Lightbulb, RefreshCw, Save, TrendingUp, TrendingDown, CheckCircle, AlertTriangle, Info, Star, Filter } from "lucide-react";

const TYPE_META: Record<string, { label: string; icon: React.FC<any>; colour: string }> = {
  warning:    { label: "Warning",    icon: AlertTriangle, colour: "text-orange-400" },
  positive:   { label: "Positive",   icon: CheckCircle,   colour: "text-brand-400" },
  tip:        { label: "Tip",        icon: Lightbulb,     colour: "text-blue-400" },
  neutral:    { label: "Info",       icon: Info,          colour: "text-slate-400" },
  alert:      { label: "Alert",      icon: AlertTriangle, colour: "text-red-400" },
  milestone:  { label: "Milestone",  icon: Star,          colour: "text-yellow-400" },
  prediction: { label: "Forecast",   icon: TrendingUp,    colour: "text-purple-400" },
};

const SEV_COLOURS: Record<string, string> = {
  high: "border-l-red-500", medium: "border-l-orange-500", low: "border-l-surface-border",
};

const EFFORT_BADGE: Record<string, string> = {
  quick: "badge-green", medium: "badge-yellow", "long-term": "badge-muted",
};

function InsightCard({ card, index }: { card: any; index: number }) {
  const meta = TYPE_META[card.insight_type] ?? TYPE_META.neutral;
  const TypeIcon = meta.icon;

  return (
    <div
      className={cn(
        "card p-4 flex gap-4 border-l-2 animate-slide-up",
        SEV_COLOURS[card.severity] ?? SEV_COLOURS.low
      )}
      style={{ animationDelay: `${index * 40}ms` }}
    >
      {/* Icon */}
      <div className="text-2xl leading-none shrink-0 w-8 text-center">{card.icon}</div>

      {/* Content */}
      <div className="flex-1 min-w-0">
        <div className="flex items-start justify-between gap-2 mb-1">
          <p className={cn("text-sm font-semibold", meta.colour)}>{card.title}</p>
          <div className="flex items-center gap-1.5 shrink-0">
            <span className="badge badge-muted text-2xs">P{card.priority}</span>
            <span className={cn("badge text-2xs capitalize", card.severity === "high" ? "badge-red" : card.severity === "medium" ? "badge-orange" : "badge-muted")}>
              {card.severity}
            </span>
          </div>
        </div>
        <p className="text-xs text-slate-400 leading-relaxed">{card.message}</p>

        {/* Metric */}
        {card.metric_value !== null && card.metric_key && (
          <p className="text-2xs text-slate-600 mt-1.5">
            {card.metric_key.replace(/_/g," ")}: <span className="text-slate-400 num">{card.metric_value?.toFixed(2)}{card.metric_unit ? ` ${card.metric_unit}` : ""}</span>
          </p>
        )}

        {/* Action */}
        {card.action_label && card.action_url && (
          <a href={card.action_url} className="inline-flex items-center gap-1 mt-2 text-xs text-brand-400 hover:text-brand-300 transition-colors">
            {card.action_label} →
          </a>
        )}
      </div>
    </div>
  );
}

export default function InsightsPage() {
  const [batch,    setBatch]    = useState<any>(null);
  const [profile,  setProfile]  = useState<any>(null);
  const [loading,  setLoading]  = useState(true);
  const [saving,   setSaving]   = useState(false);
  const [filter,   setFilter]   = useState<string | null>(null);

  const fetchInsights = async () => {
    setLoading(true);
    try {
      const [b, p] = await Promise.allSettled([
        insightApi.generate(12, true),
        insightApi.profile(),
      ]);
      if (b.status === "fulfilled") setBatch(b.value);
      if (p.status === "fulfilled") setProfile(p.value);
    } finally { setLoading(false); }
  };

  const persistInsights = async () => {
    setSaving(true);
    try {
      const res: any = await insightApi.persist(12);
      toast.success(res.message ?? "Insights saved");
    } catch { toast.error("Could not save insights"); }
    finally { setSaving(false); }
  };

  useEffect(() => { fetchInsights(); }, []);

  const insights: any[] = batch?.insights ?? [];
  const filtered = filter ? insights.filter(i => i.insight_type === filter) : insights;
  const typeFilter = Object.keys(batch?.by_type ?? {});

  const PERSONA_META: Record<string, { label: string; icon: string; desc: string }> = {
    saver:     { label: "Saver",      icon: "🏦", desc: "You're building strong financial habits." },
    balanced:  { label: "Balanced",   icon: "⚖️", desc: "Good mix of spending and saving." },
    lifestyle: { label: "Lifestyle",  icon: "🛍️", desc: "High discretionary spending detected." },
    impulsive: { label: "Impulsive",  icon: "⚡", desc: "Irregular spending patterns." },
  };
  const personaMeta = PERSONA_META[profile?.persona ?? "balanced"];

  return (
    <DashboardLayout>
      {/* Header */}
      <div className="flex items-center justify-between mb-4">
        <div>
          <SectionHeader title="Financial Insights" />
          <p className="text-xs text-slate-500 mt-0.5">
            {batch?.data_window ?? "Loading…"} · {insights.length} insights
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button onClick={persistInsights} disabled={saving || loading} className="btn-secondary btn-sm">
            <Save size={13} className={cn(saving && "animate-pulse")} />
            {saving ? "Saving…" : "Save to feed"}
          </button>
          <button onClick={fetchInsights} disabled={loading} className="btn-ghost btn-sm">
            <RefreshCw size={13} className={cn(loading && "animate-spin")} />
          </button>
        </div>
      </div>

      <div className="grid lg:grid-cols-3 gap-4">
        {/* Insight list */}
        <div className="lg:col-span-2 space-y-3">
          {/* Type filter pills */}
          {typeFilter.length > 1 && (
            <div className="flex flex-wrap gap-2 pb-1">
              <button onClick={() => setFilter(null)} className={cn("badge text-xs cursor-pointer transition-all", !filter ? "badge-green" : "badge-muted")}>
                All ({insights.length})
              </button>
              {typeFilter.map(t => (
                <button key={t} onClick={() => setFilter(f => f === t ? null : t)}
                  className={cn("badge text-xs cursor-pointer capitalize transition-all",
                    filter === t ? (TYPE_META[t]?.colour.replace("text-","") === "brand" ? "badge-green" : "badge-orange") : "badge-muted")}>
                  {TYPE_META[t]?.label ?? t} ({batch.by_type[t]})
                </button>
              ))}
            </div>
          )}

          {loading ? (
            [...Array(6)].map((_, i) => <Skeleton key={i} className="h-24 rounded-xl" />)
          ) : filtered.length > 0 ? (
            filtered.map((card, i) => <InsightCard key={i} card={card} index={i} />)
          ) : (
            <EmptyState icon={<Lightbulb size={28} />}
              title={filter ? "No insights of this type" : "No insights generated"}
              description="Upload transactions and refresh to generate personalised insights."
              action={<button onClick={fetchInsights} className="btn-primary btn-sm"><RefreshCw size={13} /> Generate</button>}
              className="py-16 card"
            />
          )}
        </div>

        {/* Right sidebar */}
        <div className="space-y-4">
          {/* Persona */}
          {profile && personaMeta && (
            <Card>
              <SectionHeader title="Your Profile" className="mb-3" />
              <div className="flex items-center gap-3 mb-3">
                <div className="w-12 h-12 rounded-2xl bg-surface-hover border border-surface-border flex items-center justify-center text-2xl">
                  {personaMeta.icon}
                </div>
                <div>
                  <p className="text-sm font-semibold text-slate-200">{personaMeta.label}</p>
                  <p className="text-2xs text-slate-500 mt-0.5">{personaMeta.desc}</p>
                </div>
              </div>

              {/* Metrics */}
              <div className="space-y-2.5">
                {[
                  { label: "Savings Rate", value: `${(profile.savings_rate * 100).toFixed(1)}%`, good: profile.savings_rate >= 0.20 },
                  { label: "Subscription Spend", value: `${(profile.subscription_pct * 100).toFixed(1)}% of income`, good: profile.subscription_pct <= 0.10 },
                  { label: "Avg Monthly Spend", value: profile.avg_monthly_spend ? `₹${profile.avg_monthly_spend.toLocaleString("en-IN")}` : "—" },
                  { label: "Data Points", value: `${profile.months_of_data} months` },
                ].map(m => (
                  <div key={m.label} className="flex items-center justify-between">
                    <span className="text-xs text-slate-500">{m.label}</span>
                    <span className={cn("text-xs font-medium num", m.good === true ? "text-brand-400" : m.good === false ? "text-orange-400" : "text-slate-200")}>
                      {m.value}
                    </span>
                  </div>
                ))}
              </div>
            </Card>
          )}

          {/* Distribution summary */}
          {batch?.by_type && Object.keys(batch.by_type).length > 0 && (
            <Card>
              <SectionHeader title="Insight Summary" className="mb-3" />
              <div className="space-y-2">
                {Object.entries(batch.by_type).map(([type, count]) => {
                  const m = TYPE_META[type];
                  if (!m) return null;
                  const Icon = m.icon;
                  return (
                    <div key={type} className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <Icon size={12} className={m.colour} />
                        <span className="text-xs text-slate-400">{m.label}</span>
                      </div>
                      <span className="text-xs text-slate-200 num font-medium">{count as number}</span>
                    </div>
                  );
                })}
              </div>
            </Card>
          )}

          {/* Severity breakdown */}
          {batch?.by_severity && (
            <Card>
              <SectionHeader title="By Severity" className="mb-3" />
              <div className="space-y-2.5">
                {[["high","High","badge-red"],["medium","Medium","badge-orange"],["low","Low","badge-muted"]].map(([k,l,b]) => (
                  batch.by_severity[k] ? (
                    <div key={k} className="flex items-center justify-between">
                      <span className={`badge ${b} text-xs`}>{l}</span>
                      <span className="text-xs text-slate-300 font-medium num">{batch.by_severity[k]}</span>
                    </div>
                  ) : null
                ))}
              </div>
            </Card>
          )}
        </div>
      </div>
    </DashboardLayout>
  );
}
