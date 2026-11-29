import type { ReactNode } from "react";
import Icon from "../Icon";

/** The one filter row for lists: a funnel, then "Name: value ▾" filters (SinglePick size="filter", MultiPick
 *  trigger="filter", a search box), then `result` on the right ("32 of 41 trades"). Filters look nothing like tabs:
 *  tabs switch views, filters narrow the list in view. */
export function FilterBar({ children, result, label = "Filters", className }: {
  children: ReactNode; result?: ReactNode; label?: string; className?: string;
}) {
  return (
    <div className={`flt-bar${className ? ` ${className}` : ""}`} role="group" aria-label={label}>
      <span className="flt-ico"><Icon name="filter" /></span>
      {children}
      {result != null && <span className="flt-result" role="status">{result}</span>}
    </div>
  );
}
