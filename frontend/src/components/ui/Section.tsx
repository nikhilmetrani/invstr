import type { ReactNode } from "react";

export function SectionHead({ title, count, children }: { title: string; count?: ReactNode; children?: ReactNode }) {
  return (
    <div className="sec-head">
      <h3>{title}</h3>
      {count !== undefined && count !== null && <span className="count">{count}</span>}
      {children && <div className="act">{children}</div>}
    </div>
  );
}
