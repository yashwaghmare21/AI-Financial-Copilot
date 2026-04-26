/**
 * components/charts/MonthlyTrendChart.tsx
 */
import React from "react";
import {
  ComposedChart, Bar, Line, XAxis, YAxis, CartesianGrid,
  Tooltip, Legend, ResponsiveContainer, ReferenceLine,
} from "recharts";
import { fmtCurrency, cn } from "@/lib/utils";

interface MonthData {
  label: string;
  total_spent: number;
  total_income: number;
  net?: number;
}

interface Props {
  data: MonthData[];
  height?: number;
  showNet?: boolean;
  showLegend?: boolean;
  className?: string;
}

const CustomTooltip = ({ active, payload, label }: any) => {
  if (!active || !payload?.length) return null;
  return (
    <div className="bg-surface-card border border-surface-border rounded-xl px-3 py-2.5 shadow-card-lg text-xs">
      <p className="font-medium text-slate-300 mb-2">{label}</p>
      {payload.map((p: any) => (
        <div key={p.name} className="flex items-center gap-2 mb-1 last:mb-0">
          <span className="w-2 h-2 rounded-full shrink-0" style={{ background: p.color }} />
          <span className="text-slate-400">{p.name}:</span>
          <span className="text-slate-100 font-medium num">{fmtCurrency(p.value, "INR", true)}</span>
        </div>
      ))}
    </div>
  );
};

export default function MonthlyTrendChart({ data, height = 240, showNet = true, showLegend = true, className }: Props) {
  if (!data?.length) {
    return <div className={cn("flex items-center justify-center text-slate-500 text-sm", className)} style={{ height }}>No monthly data</div>;
  }
  return (
    <ResponsiveContainer width="100%" height={height} className={className}>
      <ComposedChart data={data} barGap={4} barSize={12}>
        <CartesianGrid vertical={false} stroke="#2a3a54" strokeDasharray="3 3" />
        <XAxis dataKey="label" tick={{ fill:"#64748b", fontSize:11 }} axisLine={false} tickLine={false} />
        <YAxis tick={{ fill:"#64748b", fontSize:11 }} axisLine={false} tickLine={false} tickFormatter={v => fmtCurrency(v,"INR",true)} />
        <Tooltip content={<CustomTooltip />} cursor={{ fill:"rgba(255,255,255,0.02)" }} />
        {showLegend && <Legend wrapperStyle={{ fontSize:11, color:"#64748b" }} />}
        <Bar dataKey="total_income" name="Income"  fill="#22c55e" opacity={0.85} radius={[3,3,0,0]} />
        <Bar dataKey="total_spent"  name="Spending" fill="#ef4444" opacity={0.85} radius={[3,3,0,0]} />
        {showNet && <Line type="monotone" dataKey="net" name="Net" stroke="#3b82f6" strokeWidth={2} dot={{ r:3, fill:"#3b82f6" }} connectNulls />}
        {showNet && <ReferenceLine y={0} stroke="#64748b" strokeDasharray="4 4" opacity={0.4} />}
      </ComposedChart>
    </ResponsiveContainer>
  );
}
