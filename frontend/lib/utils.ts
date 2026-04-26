/**
 * lib/utils.ts — Shared utility functions.
 */
import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";
import { format, formatDistanceToNow, parseISO, isValid } from "date-fns";

/** Tailwind class merger */
export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/** Format Indian Rupee amounts */
export function fmtCurrency(
  amount: number,
  currency = "INR",
  compact = false
): string {
  if (compact) {
    const abs = Math.abs(amount);
    const sign = amount < 0 ? "-" : "";
    if (abs >= 10_00_000) return `${sign}₹${(abs / 10_00_000).toFixed(1)}L`;
    if (abs >= 1_000)     return `${sign}₹${(abs / 1_000).toFixed(1)}K`;
    return `${sign}₹${abs.toFixed(0)}`;
  }
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency,
    maximumFractionDigits: 0,
  }).format(amount);
}

/** Format a percentage */
export function fmtPct(value: number, decimals = 1): string {
  return `${(value * 100).toFixed(decimals)}%`;
}

/** Format a date string */
export function fmtDate(d: string | Date, fmt = "dd MMM yyyy"): string {
  if (!d) return "—";
  try {
    const date = typeof d === "string" ? parseISO(d) : d;
    return isValid(date) ? format(date, fmt) : "—";
  } catch {
    return "—";
  }
}

/** Relative time */
export function fmtRelative(d: string | Date): string {
  try {
    const date = typeof d === "string" ? parseISO(d) : d;
    return isValid(date) ? formatDistanceToNow(date, { addSuffix: true }) : "—";
  } catch {
    return "—";
  }
}

/** Format number with locale separators */
export function fmtNumber(n: number, decimals = 0): string {
  return new Intl.NumberFormat("en-IN", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(n);
}

/** Clamp a value between min and max */
export function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), max);
}

/** Get category colour */
export const CATEGORY_COLOURS: Record<string, string> = {
  Food:          "#f97316",
  Shopping:      "#3b82f6",
  Travel:        "#8b5cf6",
  Bills:         "#ef4444",
  Entertainment: "#ec4899",
  Subscriptions: "#06b6d4",
  Health:        "#22c55e",
  Education:     "#eab308",
  Transfers:     "#94a3b8",
  Other:         "#64748b",
};

export function categoryColour(cat: string): string {
  return CATEGORY_COLOURS[cat] ?? "#64748b";
}

export const CATEGORY_ICONS: Record<string, string> = {
  Food: "🍔", Shopping: "🛍️", Travel: "✈️", Bills: "🏠",
  Entertainment: "🎬", Subscriptions: "📱", Health: "💊",
  Education: "📚", Transfers: "💸", Other: "📦",
};

export function categoryIcon(cat: string): string {
  return CATEGORY_ICONS[cat] ?? "💰";
}

/** Risk level badge classes */
export function riskBadgeClass(level: string): string {
  const map: Record<string, string> = {
    none:     "badge-green",
    low:      "badge-yellow",
    medium:   "badge-orange",
    high:     "badge-red",
    critical: "risk-critical",
  };
  return map[level] ?? "badge-muted";
}

/** Health score grade colour */
export function gradeColour(grade: string): string {
  const map: Record<string, string> = {
    A: "#22c55e", B: "#84cc16", C: "#eab308",
    D: "#f97316", F: "#ef4444",
  };
  return map[grade] ?? "#64748b";
}

/** Truncate text */
export function truncate(text: string, max = 40): string {
  return text.length > max ? `${text.slice(0, max)}…` : text;
}

/** Sleep helper for demos */
export const sleep = (ms: number) => new Promise(r => setTimeout(r, ms));

/** Build query string */
export function buildQS(params: Record<string, unknown>): string {
  const q = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") q.append(k, String(v));
  });
  return q.toString();
}

/** Validate email */
export function isValidEmail(email: string): boolean {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email);
}

/** Get initials from name */
export function getInitials(name: string): string {
  return name
    .split(" ")
    .slice(0, 2)
    .map(w => w[0]?.toUpperCase() ?? "")
    .join("");
}
