/**
 * components/charts/CategoryPieChart.tsx
 * Reusable donut chart for category spending breakdown.
 */
import React from "react";
import { PieChart, Pie, Cell, ResponsiveContainer, Tooltip, Legend } from "recharts";
import { categoryColour, categoryIcon, fmtCurrency, cn } from "@/lib/utils";

interface CategoryData {
  category: string;
  total: number;
  count: number;
  percentage: number;
  avg?: number;
}

interface Props {
  categories: CategoryData[];
  height?: number;
  showLegend?: boolean;
  currency?: string;
  className?: string;
  compact?: boolean;
}

const CustomTooltip = ({ active, payload }: any) => {
  if (!active || !payload?.[0]) return null;
  const d = payload[0].payload;
  return (
    <div className="bg-surface-card border border-surface-border rounded-xl px-3 py-2.5 shadow-card-lg text-xs">
      <p className="font-medium text-slate-200 mb-1">{categoryIcon(d.category)} {d.category}</p>
      <p className="text-slate-300">Total: <span className="text-slate-100 font-medium num">{fmtCurrency(d.total, "INR", true)}</span></p>
      <p className="text-slate-500">{d.count} transactions · {d.percentage?.toFixed(1)}%</p>
    </div>
  );
};

export default function CategoryPieChart({ categories, height = 200, showLegend = true, currency = "INR", className, compact = false }: Props) {
  if (!categories?.length) {
    return <div className={cn("flex items-center justify-center text-slate-500 text-sm", className)} style={{ height }}>No data</div>;
  }

  return (
    <div className={cn("w-full", className)}>
      <ResponsiveContainer width="100%" height={height}>
        <PieChart>
          <Pie
            data={categories}
            dataKey="total"
            nameKey="category"
            cx="50%"
            cy="50%"
            innerRadius={compact ? 40 : 52}
            outerRadius={compact ? 60 : 76}
            paddingAngle={2}
            strokeWidth={0}
          >
            {categories.map((c) => (
              <Cell key={c.category} fill={categoryColour(c.category)} opacity={0.9} />
            ))}
          </Pie>
          <Tooltip content={<CustomTooltip />} />
        </PieChart>
      </ResponsiveContainer>

      {showLegend && (
        <div className="mt-2 space-y-1.5 max-h-40 overflow-y-auto scrollbar-none px-1">
          {categories.slice(0, 8).map((c) => (
            <div key={c.category} className="flex items-center justify-between text-xs">
              <div className="flex items-center gap-2">
                <span className="w-2 h-2 rounded-full shrink-0" style={{ background: categoryColour(c.category) }} />
                <span className="text-slate-400">{c.category}</span>
              </div>
              <div className="flex items-center gap-2 text-right">
                <span className="text-slate-200 num">{fmtCurrency(c.total, currency, true)}</span>
                <span className="text-slate-600 w-10">{c.percentage?.toFixed(1)}%</span>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
