/**
 * components/ui/Card.tsx — Dark-themed card shell.
 */
import clsx from "clsx";

interface CardProps {
  children: React.ReactNode;
  className?: string;
  title?: string;
  subtitle?: string;
  action?: React.ReactNode;
}

export default function Card({ children, className, title, subtitle, action }: CardProps) {
  return (
    <div
      className={clsx(
        "bg-surface-card border border-surface-border rounded-xl p-5",
        className
      )}
    >
      {(title || action) && (
        <div className="flex items-start justify-between mb-4">
          <div>
            {title && <h3 className="font-semibold text-white text-sm">{title}</h3>}
            {subtitle && <p className="text-xs text-surface-muted mt-0.5">{subtitle}</p>}
          </div>
          {action && <div>{action}</div>}
        </div>
      )}
      {children}
    </div>
  );
}

/** Metric tile inside a card */
export function StatTile({
  label,
  value,
  change,
  icon,
  color = "green",
}: {
  label: string;
  value: string;
  change?: string;
  icon?: React.ReactNode;
  color?: "green" | "red" | "blue" | "yellow";
}) {
  const colorMap = {
    green:  "text-brand-500",
    red:    "text-red-400",
    blue:   "text-blue-400",
    yellow: "text-yellow-400",
  };

  return (
    <div className="bg-surface-card border border-surface-border rounded-xl p-4">
      <div className="flex items-center justify-between mb-3">
        <span className="text-xs text-surface-muted uppercase tracking-wider">{label}</span>
        {icon && <span className={colorMap[color]}>{icon}</span>}
      </div>
      <p className="text-2xl font-bold text-white">{value}</p>
      {change && <p className={clsx("text-xs mt-1", colorMap[color])}>{change}</p>}
    </div>
  );
}
