/**
 * components/health/HealthScoreRing.tsx
 * Animated SVG ring showing the composite health score.
 */
import React from "react";
import { gradeColour, cn } from "@/lib/utils";

interface Props {
  score: number;
  grade: string;
  status: string;
  size?: "sm" | "md" | "lg";
  showLabel?: boolean;
  className?: string;
}

const SIZES = {
  sm: { total: 64, r: 26, strokeWidth: 6, scoreClass: "text-lg",  gradeClass: "text-2xs" },
  md: { total: 96, r: 38, strokeWidth: 8, scoreClass: "text-2xl", gradeClass: "text-xs" },
  lg: { total: 128, r: 50, strokeWidth: 10, scoreClass: "text-4xl", gradeClass: "text-sm" },
};

export default function HealthScoreRing({ score, grade, status, size = "md", showLabel = false, className }: Props) {
  const { total, r, strokeWidth, scoreClass, gradeClass } = SIZES[size];
  const circumference = 2 * Math.PI * r;
  const dashOffset    = circumference * (1 - score / 100);
  const colour        = gradeColour(grade);

  return (
    <div className={cn("flex flex-col items-center gap-2", className)}>
      <div className="relative" style={{ width: total, height: total }}>
        <svg
          viewBox={`0 0 ${total} ${total}`}
          className="w-full h-full -rotate-90"
        >
          {/* Track */}
          <circle
            cx={total / 2} cy={total / 2} r={r}
            fill="none"
            stroke="#2a3a54"
            strokeWidth={strokeWidth}
          />
          {/* Progress */}
          <circle
            cx={total / 2} cy={total / 2} r={r}
            fill="none"
            stroke={colour}
            strokeWidth={strokeWidth}
            strokeLinecap="round"
            strokeDasharray={circumference}
            strokeDashoffset={dashOffset}
            style={{ transition: "stroke-dashoffset 1s cubic-bezier(0.16, 1, 0.3, 1)" }}
          />
        </svg>

        {/* Label */}
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          <span className={cn("font-display font-bold text-slate-100 leading-none", scoreClass)}>
            {score}
          </span>
          <span className={cn("font-bold mt-0.5", gradeClass)} style={{ color: colour }}>
            {grade}
          </span>
        </div>
      </div>

      {showLabel && (
        <p className="text-xs text-slate-400 capitalize">{status}</p>
      )}
    </div>
  );
}
