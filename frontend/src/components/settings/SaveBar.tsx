import { Button } from "../ui";

/** Sticks to the bottom while something is unsaved; after a save it shows "Saved." until the page clears `saved`. */
export default function SaveBar({ changed, saving, saved, error, onDiscard, onSave }: {
  changed: string[]; saving: boolean; saved: boolean; error?: string | null; onDiscard: () => void; onSave: () => void;
}) {
  if (changed.length === 0 && !saved) return null;
  const n = changed.length;
  return (
    <div className="set-save" role="region" aria-label="Save">
      {n > 0 ? (
        <>
          <div className="set-save-w">
            <b>{n} unsaved change{n === 1 ? "" : "s"}</b> <span className="muted">· {changed.join(", ")}</span>
            {error && <p className="error" role="alert">{error}</p>}
          </div>
          <Button kind="quiet" onClick={onDiscard} disabled={saving}>Discard</Button>
          <Button kind="primary" onClick={onSave} disabled={saving}>{saving ? "Saving…" : "Save changes"}</Button>
        </>
      ) : <div className="set-save-w up" role="status">Saved.</div>}
    </div>
  );
}
