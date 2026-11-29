import type { ReactNode } from "react";
import type { HistoryRange } from "../../api";
import { RANGES } from "../valueBits";

export function Seg<T extends string>({ label, value, options, onChange, block, disabled }: {
  label: string; value: T; options: { value: T; label: ReactNode; count?: number; disabled?: boolean; title?: string }[];
  onChange: (v: T) => void; block?: boolean; disabled?: boolean;
}) {
  return (
    <div className={block ? "seg seg-l seg-block" : "seg seg-l"} role="group" aria-label={label}>
      {options.map((o) => (
        <button key={o.value} type="button" aria-pressed={o.value === value} disabled={disabled || o.disabled} title={o.title} onClick={() => onChange(o.value)}>
          {o.label}{o.count !== undefined && <span className="n">{o.count}</span>}
        </button>
      ))}
    </div>
  );
}

export function Range<T extends string = HistoryRange>({ value, onChange, options }: {
  value: T; onChange: (v: T) => void; options?: { value: T; label: string; disabled?: boolean; title?: string }[];
}) {
  const list: { value: T; label: string; disabled?: boolean; title?: string }[] = options ?? (RANGES as unknown as { value: T; label: string }[]);
  return (
    <div className="range" role="group" aria-label="Chart range">
      {list.map((r) => (
        <button key={r.value} type="button" aria-pressed={r.value === value} disabled={r.disabled} title={r.title} onClick={() => onChange(r.value)}>{r.label}</button>
      ))}
    </div>
  );
}
