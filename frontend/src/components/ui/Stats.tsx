import type { ReactNode } from "react";

export function StatStrip({ children }: { children: ReactNode }) {
  return <div className="stats">{children}</div>;
}

export function Stat({ label, value, sub, tone, meter }: {
  label: string; value: ReactNode; sub?: ReactNode; tone?: "up" | "down";
  meter?: { pct: number; warnAt?: number };
}) {
  const pct = meter ? Math.max(0, Math.min(100, meter.pct)) : 0;
  return (
    <div className="stat">
      <div className="stat-label">{label}</div>
      <div className={tone ? `stat-value ${tone}` : "stat-value"}>{value}</div>
      {sub !== undefined && sub !== null && <div className="stat-sub">{sub}</div>}
      {meter && (
        <div className={meter.pct >= (meter.warnAt ?? 75) ? "meter warn" : "meter"} aria-hidden="true">
          <i style={{ width: `${pct}%` }} />
        </div>
      )}
    </div>
  );
}
