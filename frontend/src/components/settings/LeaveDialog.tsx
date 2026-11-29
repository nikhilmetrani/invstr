import { useEffect, useId, useRef } from "react";
import { Button } from "../ui";

/** "A, B and C". */
export const andList = (xs: string[]) => xs.length <= 1 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`;

/** Asked when leaving the page with unsaved changes. Escape stays. */
export default function LeaveDialog({ name, changed, saving, onStay, onLeave, onSaveLeave }: {
  name: string; changed: string[]; saving?: boolean; onStay: () => void; onLeave: () => void; onSaveLeave: () => void;
}) {
  const tid = useId(), did = useId();
  const ref = useRef<HTMLDivElement>(null);
  const stay = useRef(onStay);
  stay.current = onStay;
  useEffect(() => {
    ref.current?.querySelector<HTMLButtonElement>(".btn-primary")?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { e.preventDefault(); stay.current(); } };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
  return (
    <div className="drawer-wrap">
      <div className="backdrop" onClick={onStay} />
      <div ref={ref} className="leave-dlg" role="alertdialog" aria-modal="true" aria-labelledby={tid} aria-describedby={did}>
        <h4 id={tid}>Save your changes?</h4>
        <p id={did} className="muted">You changed {andList(changed)} on {name}.</p>
        <div className="leave-dlg-a">
          <Button kind="quiet" onClick={onLeave} disabled={saving}>Leave without saving</Button>
          <Button kind="primary" onClick={onSaveLeave} disabled={saving}>{saving ? "Saving…" : "Save and leave"}</Button>
        </div>
      </div>
    </div>
  );
}
