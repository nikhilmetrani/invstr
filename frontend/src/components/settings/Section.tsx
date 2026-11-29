import { useId, type ReactNode } from "react";
import type { Form, FieldErrors } from "./settingsForm";

/** What every form section receives from the page. */
export interface SectionProps { f: Form; set: (f: Form) => void; errors: FieldErrors }

/** A settings card: the hash target `id`, an h3 title and a one-line description. `dirty` marks unsaved changes. */
export function SettingsSection({ id, title, description, dirty, children }: {
  id: string; title: string; description?: ReactNode; dirty?: boolean; children: ReactNode;
}) {
  const hid = useId();
  return (
    <section id={id} aria-labelledby={hid} className={`set-sec${id === "delete" ? " danger" : ""}`} data-dirty={dirty ? "true" : undefined}>
      <h3 id={hid}>{title}</h3>
      {description && <p className="set-desc">{description}</p>}
      {children}
    </section>
  );
}

export function FieldError({ id, message }: { id: string; message?: string }) {
  return message ? <p className="fld-err" id={id} role="alert">{message}</p> : null;
}

/** A labelled input row: the label and help line on the left, the control and unit on the right, the error below. */
export function Field({ label, help, unit, error, children }: {
  label: string; help?: string; unit?: string; error?: string;
  children: (a: { id: string; "aria-invalid": boolean; "aria-describedby": string | undefined }) => ReactNode;
}) {
  const id = useId();
  const errId = `${id}-err`;
  const helpId = `${id}-help`;
  const described = [help ? helpId : "", error ? errId : ""].filter(Boolean).join(" ") || undefined;
  return (
    <>
      <div className="fld">
        <div>
          <label htmlFor={id}>{label}</label>
          {help && <span className="help" id={helpId}>{help}</span>}
        </div>
        <span className="fld-ctl">
          {children({ id, "aria-invalid": !!error, "aria-describedby": described })}
          {unit && <span className="muted">{unit}</span>}
        </span>
      </div>
      <FieldError id={errId} message={error} />
    </>
  );
}

/** A number field of the form, kept as the typed string. */
export function NumField({ k, label, help, unit, f, set, errors, placeholder }: SectionProps & {
  k: "risk_pct" | "concentration_pct" | "stop_pct" | "commission_per_trade" | "short_margin_pct" | "borrow_fee_pct" | "short_stop_pct";
  label: string; help?: string; unit?: string; placeholder?: string;
}) {
  return (
    <Field label={label} help={help} unit={unit} error={errors[k]}>
      {(a) => <input {...a} type="number" step="any" min="0" placeholder={placeholder} value={f[k]} onChange={(e) => set({ ...f, [k]: e.target.value })} />}
    </Field>
  );
}

/** The "switch + title + help line" row. */
export function SwitchRow({ label, help, on, onChange }: { label: string; help: ReactNode; on: boolean; onChange: (on: boolean) => void }) {
  return (
    <div className="sw-row">
      <button type="button" role="switch" className="switch" aria-checked={on} aria-label={label} onClick={() => onChange(!on)}><i aria-hidden="true" /></button>
      <div><b>{label}</b><span className="help">{help}</span></div>
    </div>
  );
}

/** True when every value is a filled-in, error-free number. */
export const usable = (values: string[], errs: (string | undefined)[] = []) =>
  values.every((v) => v.trim() !== "" && Number.isFinite(Number(v))) && errs.every((e) => !e);
