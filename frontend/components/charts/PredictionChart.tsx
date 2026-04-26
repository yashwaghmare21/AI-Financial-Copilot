/**
 * components/charts/PredictionChart.tsx — Prophet forecast area chart.
 */
"use client";
import {
  AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip,
  ResponsiveContainer, ReferenceLine,
} from "recharts";

interface Props {
  data: { date: string; predicted_balance: number; lower_bound: number; upper_bound: number }[];
}

const fmt = (v: number) => `₹${(v / 1000).toFixed(0)}k`;

export default function PredictionChart({ data }: Props) {
  if (!data.length) return <p className="text-surface-muted text-sm">No data</p>;

  return (
    <ResponsiveContainer width="100%" height={300}>
      <AreaChart data={data}>
        <defs>
          <linearGradient id="predGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%"  stopColor="#22c55e" stopOpacity={0.3} />
            <stop offset="95%" stopColor="#22c55e" stopOpacity={0}   />
          </linearGradient>
          <linearGradient id="ciGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%"  stopColor="#3b82f6" stopOpacity={0.15} />
            <stop offset="95%" stopColor="#3b82f6" stopOpacity={0}   />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
        <XAxis dataKey="date" tick={{ fill: "#94a3b8", fontSize: 10 }} axisLine={false}
          tickFormatter={(v) => v.slice(5)} />
        <YAxis tickFormatter={fmt} tick={{ fill: "#94a3b8", fontSize: 11 }} axisLine={false} />
        <Tooltip
          formatter={(value: number) => [`₹${value.toLocaleString("en-IN")}`, ""]}
          contentStyle={{ background: "#1e293b", border: "1px solid #334155", borderRadius: 8 }}
          labelStyle={{ color: "#fff" }}
          itemStyle={{ color: "#94a3b8" }}
        />
        <ReferenceLine y={0} stroke="#ef4444" strokeDasharray="4 4" />
        <Area type="monotone" dataKey="upper_bound"    stroke="none" fill="url(#ciGrad)"   />
        <Area type="monotone" dataKey="predicted_balance" stroke="#22c55e" strokeWidth={2}
          fill="url(#predGrad)" />
        <Area type="monotone" dataKey="lower_bound"    stroke="none" fill="none" />
      </AreaChart>
    </ResponsiveContainer>
  );
}
