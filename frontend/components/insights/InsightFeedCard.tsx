/**
 * components/insights/InsightFeedCard.tsx
 * Single insight card for the feed — supports all 7 insight types.
 */
import React from "react";
import { cn } from "@/lib/utils";
import {
  AlertTriangle, CheckCircle, Lightbulb, Info,
  TrendingUp, Star, Bell,
} from "lucide-react";
import type { InsightCard } from "@/types";

interface Props {
  card: InsightCard;
  index?: number;
  onAction?: () => void;
  compact?: boolean;
}

const TYPE_STYLES: Record<string, {
  borderColour: string;
  iconColour: string;
  Icon: React.FC<{ size: number; className?: string }>;
  badgeClass: string;
}> = {
  warning:    { borderColour: "border-l-orange-500",  iconColour: "text-orange-400",  Icon: AlertTriangle, badgeClass: "badge-orange" },
  positive:   { borderColour: "border-l-brand-500",   iconColour: "text-brand-400",   Icon: CheckCircle,   badgeClass: "badge-green"  },
  tip:        { borderColour: "border-l-blue-500",    iconColour: "text-blue-400",    Icon: Lightbulb,     badgeClass: "badge-blue"   },
  neutral:    { borderColour: "border-l-surface-muted",iconColour:"text-slate-400",   Icon: Info,          badgeClass: "badge-muted"  },
  alert:      { borderColour: "border-l-red-500",     iconColour: "text-red-400",     Icon: Bell,          badgeClass: "badge-red"    },
  milestone:  { borderColour: "border-l-yellow-500",  iconColour: "text-yellow-400",  Icon: Star,          badgeClass: "badge-yellow" },
  prediction: { borderColour: "border-l-purple-500",  iconColour: "text-purple-400",  Icon: TrendingUp,    badgeClass: "badge-purple" },
};

export default function InsightFeedCard({ card, index = 0, onAction, compact = false }: Props) {
  const style = TYPE_STYLES[card.insight_type] ?? TYPE_STYLES.neutral;

  return (
    <div
      className={cn(
        "card border-l-2 animate-slide-up",
        style.borderColour,
        compact ? "p-3" : "p-4"
      )}
      style={{ animationDelay: `${index * 40}ms` }}
    >
      <div className="flex gap-3">
        {/* Emoji icon */}
        <div className={cn("shrink-0 mt-0.5", compact ? "text-lg" : "text-2xl")}>
          {card.icon}
        </div>

        {/* Body */}
        <div className="flex-1 min-w-0">
          <div className="flex items-start justify-between gap-2 mb-1">
            <p className={cn("font-semibold leading-tight", style.iconColour, compact ? "text-xs" : "text-sm")}>
              {card.title}
            </p>
            <div className="flex items-center gap-1 shrink-0">
              <span className={cn("badge text-2xs capitalize", style.badgeClass)}>
                {card.insight_type === "milestone" ? "🏆" : ""}{card.insight_type}
              </span>
              {card.severity !== "low" && (
                <span className={cn("badge text-2xs", card.severity === "high" ? "badge-red" : "badge-orange")}>
                  {card.severity}
                </span>
              )}
            </div>
          </div>

          <p className={cn("text-slate-400 leading-relaxed", compact ? "text-2xs" : "text-xs")}>
            {card.message}
          </p>

          {/* Metric */}
          {!compact && card.metric_value !== null && card.metric_key && (
            <p className="text-2xs text-slate-600 mt-1.5">
              {card.metric_key.replace(/_/g, " ")}:{" "}
              <span className="text-slate-400 num font-medium">
                {card.metric_value?.toFixed(2)}{card.metric_unit ? ` ${card.metric_unit}` : ""}
              </span>
            </p>
          )}

          {/* Action CTA */}
          {card.action_label && (card.action_url || onAction) && (
            <a
              href={card.action_url ?? "#"}
              onClick={onAction}
              className="inline-flex items-center gap-1 mt-2 text-xs text-brand-400 hover:text-brand-300 transition-colors"
            >
              {card.action_label} →
            </a>
          )}
        </div>
      </div>
    </div>
  );
}
