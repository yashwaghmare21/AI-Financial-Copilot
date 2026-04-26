/**
 * components/ui/index.tsx — Core reusable UI primitives.
 */
import React from "react";
import { cn } from "@/lib/utils";
import { TrendingUp, TrendingDown, Minus } from "lucide-react";

// ── Card ──────────────────────────────────────────────────────────────────────
interface CardProps extends React.HTMLAttributes<HTMLDivElement> {
  variant?: "default" | "hover" | "glass";
  padding?: "none" | "sm" | "md" | "lg";
}

export function Card({ children, className, variant = "default", padding = "md", ...props }: CardProps) {
  return (
    <div
      className={cn(
        variant === "default" && "card",
        variant === "hover"   && "card-hover",
        variant === "glass"   && "card-glass",
        padding === "none" && "",
        padding === "sm"   && "p-4",
        padding === "md"   && "p-5",
        padding === "lg"   && "p-6",
        className
      )}
      {...props}
    >
      {children}
    </div>
  );
}

// ── StatTile ──────────────────────────────────────────────────────────────────
interface StatTileProps {
  label: string;
  value: string;
  delta?: { value: number; label?: string; higher_is_better?: boolean };
  icon?: React.ReactNode;
  accent?: string;
  className?: string;
  loading?: boolean;
}

export function StatTile({ label, value, delta, icon, accent, className, loading }: StatTileProps) {
  if (loading) {
    return (
      <div className={cn("stat-tile", className)}>
        <div className="skeleton h-3 w-24 rounded" />
        <div className="skeleton h-7 w-32 rounded mt-1" />
        <div className="skeleton h-3 w-20 rounded mt-1" />
      </div>
    );
  }

  const DeltaIcon = delta
    ? delta.value > 0 ? TrendingUp : delta.value < 0 ? TrendingDown : Minus
    : null;

  const deltaClass = delta
    ? delta.value === 0
      ? "stat-delta-flat"
      : delta.higher_is_better !== false
        ? delta.value > 0 ? "stat-delta-up" : "stat-delta-down"
        : delta.value < 0 ? "stat-delta-up" : "stat-delta-down"
    : "";

  return (
    <div className={cn("stat-tile", className)}>
      <div className="flex items-start justify-between">
        <p className="stat-label">{label}</p>
        {icon && (
          <div className={cn("p-2 rounded-lg", accent ?? "bg-surface-hover")}>
            {icon}
          </div>
        )}
      </div>
      <p className="stat-value animate-count-up">{value}</p>
      {delta && DeltaIcon && (
        <div className={deltaClass}>
          <DeltaIcon size={12} />
          <span>{Math.abs(delta.value).toFixed(1)}%</span>
          {delta.label && <span className="text-slate-500">{delta.label}</span>}
        </div>
      )}
    </div>
  );
}

// ── Badge ─────────────────────────────────────────────────────────────────────
interface BadgeProps {
  variant?: "green" | "red" | "yellow" | "blue" | "orange" | "purple" | "muted";
  children: React.ReactNode;
  className?: string;
  dot?: boolean;
}

export function Badge({ variant = "muted", children, className, dot }: BadgeProps) {
  const cls = `badge-${variant}`;
  return (
    <span className={cn("badge", cls, className)}>
      {dot && <span className={cn("w-1.5 h-1.5 rounded-full", `bg-current`)} />}
      {children}
    </span>
  );
}

// ── Skeleton ──────────────────────────────────────────────────────────────────
export function Skeleton({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("skeleton", className)} {...props} />;
}

export function SkeletonCard({ lines = 3 }: { lines?: number }) {
  return (
    <div className="card p-5 space-y-3">
      {Array.from({ length: lines }).map((_, i) => (
        <Skeleton key={i} className={cn("h-4 rounded", i === 0 && "w-1/3", i === 1 && "w-1/2 h-8", i > 1 && "w-full")} />
      ))}
    </div>
  );
}

// ── Empty state ───────────────────────────────────────────────────────────────
interface EmptyStateProps {
  icon?: React.ReactNode;
  title: string;
  description?: string;
  action?: React.ReactNode;
  className?: string;
}

export function EmptyState({ icon, title, description, action, className }: EmptyStateProps) {
  return (
    <div className={cn("flex flex-col items-center justify-center py-16 text-center", className)}>
      {icon && (
        <div className="w-16 h-16 rounded-2xl bg-surface-hover border border-surface-border flex items-center justify-center text-slate-500 mb-4">
          {icon}
        </div>
      )}
      <p className="font-medium text-slate-300 text-sm">{title}</p>
      {description && <p className="text-slate-500 text-xs mt-1 max-w-xs">{description}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

// ── Spinner ───────────────────────────────────────────────────────────────────
export function Spinner({ size = 18, className }: { size?: number; className?: string }) {
  return (
    <svg className={cn("animate-spin text-brand-500", className)} width={size} height={size}
      viewBox="0 0 24 24" fill="none">
      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="3" />
      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
    </svg>
  );
}

// ── Progress bar ──────────────────────────────────────────────────────────────
interface ProgressBarProps {
  value: number;       // 0–100
  max?: number;
  colour?: string;
  height?: string;
  animated?: boolean;
  className?: string;
}

export function ProgressBar({ value, max = 100, colour = "#22c55e", height = "h-1.5", animated, className }: ProgressBarProps) {
  const pct = Math.min((value / max) * 100, 100);
  return (
    <div className={cn("w-full bg-surface-hover rounded-full overflow-hidden", height, className)}>
      <div
        className={cn("h-full rounded-full transition-all duration-700", animated && "animate-pulse-brand")}
        style={{ width: `${pct}%`, backgroundColor: colour }}
      />
    </div>
  );
}

// ── Section header ────────────────────────────────────────────────────────────
interface SectionHeaderProps {
  title: string;
  subtitle?: string;
  action?: React.ReactNode;
  className?: string;
}

export function SectionHeader({ title, subtitle, action, className }: SectionHeaderProps) {
  return (
    <div className={cn("flex items-start justify-between gap-4", className)}>
      <div>
        <h2 className="section-title">{title}</h2>
        {subtitle && <p className="section-subtitle">{subtitle}</p>}
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  );
}

// ── Divider ───────────────────────────────────────────────────────────────────
export function Divider({ className }: { className?: string }) {
  return <div className={cn("divider my-4", className)} />;
}

// ── Tooltip wrapper ───────────────────────────────────────────────────────────
export function Tooltip({ children, content }: { children: React.ReactNode; content: string }) {
  return (
    <div className="relative group inline-flex">
      {children}
      <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-2 px-2 py-1 bg-slate-900 border border-surface-border text-xs text-slate-200 rounded-md whitespace-nowrap opacity-0 group-hover:opacity-100 pointer-events-none transition-opacity z-50 shadow-card">
        {content}
        <div className="absolute top-full left-1/2 -translate-x-1/2 border-4 border-transparent border-t-slate-900" />
      </div>
    </div>
  );
}
