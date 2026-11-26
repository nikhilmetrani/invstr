import type { KeyboardEvent, ReactNode } from "react";

export function Tabs<T extends string>({ label, value, tabs, onChange, idPrefix }: {
  label: string; value: T; tabs: { value: T; label: ReactNode }[]; onChange: (v: T) => void;
  /** Gives each tab `<prefix>-<value>` and aria-controls `<prefix>-panel-<value>`. */
  idPrefix?: string;
}) {
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const keys = ["ArrowLeft", "ArrowRight", "Home", "End"];
    if (!keys.includes(e.key) || !tabs.length) return;
    e.preventDefault();
    const at = Math.max(0, tabs.findIndex((t) => t.value === value));
    const n = tabs.length;
    const to = e.key === "Home" ? 0 : e.key === "End" ? n - 1
      : e.key === "ArrowRight" ? (at + 1) % n : (at - 1 + n) % n;
    onChange(tabs[to].value);
    e.currentTarget.querySelectorAll<HTMLElement>('[role="tab"]')[to]?.focus();
  };
  return (
    <div className="tabs tabs-l" role="tablist" aria-label={label} onKeyDown={onKeyDown}>
      {tabs.map((t) => (
        <button key={t.value} type="button" role="tab"
          id={idPrefix ? `${idPrefix}-${t.value}` : undefined}
          aria-controls={idPrefix ? `${idPrefix}-panel-${t.value}` : undefined} aria-selected={t.value === value}
          tabIndex={t.value === value ? 0 : -1} onClick={() => onChange(t.value)}>{t.label}</button>
      ))}
    </div>
  );
}
