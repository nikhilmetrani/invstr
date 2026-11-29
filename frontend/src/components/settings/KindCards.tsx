import { useId, useRef, type KeyboardEvent } from "react";
import type { AccountKind } from "../../api";

const KINDS: { value: AccountKind; title: string; text: string }[] = [
  { value: "INVESTING", title: "Investing",
    text: "Daily signals and orders that fill at the next open. Hold for days to months. Import your real holdings any time." },
  { value: "DAY", title: "Day trading",
    text: "Bracket orders on 1-minute bars during the session, closed by the end of the day. Cash in CAD and USD." },
];

/** The kind of a new account as two radio cards; arrow keys move the choice and the focus. */
export default function KindCards({ value, onChange }: { value: AccountKind; onChange: (k: AccountKind) => void }) {
  const id = useId();
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const onKey = (e: KeyboardEvent, i: number) => {
    const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const n = (i + step + KINDS.length) % KINDS.length;
    onChange(KINDS[n].value);
    refs.current[n]?.focus();
  };
  return (
    <div role="radiogroup" aria-label="Kind of account" className="kind-cards">
      {KINDS.map((k, i) => {
        const on = k.value === value;
        return (
          <button key={k.value} ref={(el) => { refs.current[i] = el; }} type="button" role="radio" aria-checked={on}
            tabIndex={on ? 0 : -1} className="kind-card" aria-labelledby={`${id}-${i}-t`} aria-describedby={`${id}-${i}-d`}
            onClick={() => onChange(k.value)} onKeyDown={(e) => onKey(e, i)}>
            <span className="kind-rd" aria-hidden="true" />
            <b id={`${id}-${i}-t`}>{k.title}</b>
            <span className="kind-d" id={`${id}-${i}-d`}>{k.text}</span>
          </button>
        );
      })}
    </div>
  );
}
