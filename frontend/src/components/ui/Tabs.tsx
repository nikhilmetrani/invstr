import type { ReactNode } from "react";

export function Tabs<T extends string>({ label, value, tabs, onChange }: {
  label: string; value: T; tabs: { value: T; label: ReactNode }[]; onChange: (v: T) => void;
}) {
  return (
    <div className="tabs tabs-l" role="tablist" aria-label={label}>
      {tabs.map((t) => (
        <button key={t.value} type="button" role="tab" aria-selected={t.value === value} onClick={() => onChange(t.value)}>{t.label}</button>
      ))}
    </div>
  );
}
