import { useState } from "react";
import type { AppStatus } from "../api";
import { ago, day, dateTime } from "../format";
import Drawer, { DrawerActions } from "./Drawer";
import { Button } from "./ui";
import { NoticeList, useNoticesOpen } from "./Notifications";
import { useStatus, type RunMutation } from "./useStatus";

type Tone = "ok" | "warn" | "bad";
interface Line { tone: Tone; text: string; when: string; check?: boolean }

export function statusLines(st: AppStatus): Line[] {
  const out: Line[] = [];
  if (st.ibkr_enabled) {
    const g = st.gateway;
    if (!g) out.push({ tone: "warn", text: "IBKR not checked yet", when: "" });
    else if (!g.connected) out.push({ tone: "bad", text: "IBKR not connected", when: g.last_connected_at ? `last ${ago(g.last_connected_at)}` : "" });
    else if (g.relogin_warning) out.push({ tone: "warn", text: "IBKR re-login due", when: dateTime(g.relogin_due_at) });
    else out.push({ tone: "ok", text: "IBKR connected", when: ago(g.checked_at) });
  }
  const r = st.last_run;
  if (st.running) out.push({ tone: "warn", text: "Updating prices…", when: "" });
  else if (!r) out.push({ tone: "warn", text: "No price update yet", when: "" });
  else if (r.status === "FAILED") out.push({ tone: "bad", text: "Price update failed", when: day(r.market_date) });
  else if (r.status !== "OK") out.push({ tone: "warn", text: "Price update incomplete", when: day(r.market_date) });
  else out.push({ tone: "ok", text: "Prices updated", when: day(r.market_date) });
  const n = st.notifications.length;
  if (n > 0)
    out.push({ tone: st.notifications.some((x) => x.tone === "bad") ? "bad" : "warn", text: `${n} to check`, when: "", check: true });
  return out;
}

const worst = (lines: Line[]): Tone =>
  lines.some((l) => l.tone === "bad") ? "bad" : lines.some((l) => l.tone === "warn") ? "warn" : "ok";

function Lines({ lines, onCheck }: { lines: Line[]; onCheck?: () => void }) {
  return (
    <ul className="plain st-lines">
      {lines.map((l) => (
        <li key={l.text} className="st">
          <span className={`dot ${l.tone}`} aria-hidden="true" />
          {l.check && onCheck
            ? <button type="button" className="st-text st-check" data-notices-trigger onClick={onCheck}>{l.text}</button>
            : <span className="st-text">{l.text}</span>}
          {l.when && <small>{l.when}</small>}
        </li>
      ))}
    </ul>
  );
}

function RunButton({ st, run }: { st: AppStatus; run: RunMutation }) {
  return (
    <>
      <Button kind="secondary" size="sm" icon="refresh" className="st-run" disabled={run.isPending || st.running}
        onClick={() => run.mutate()}>{st.running ? "Updating…" : "Run now"}</Button>
      {run.isError && <p className="error small" role="alert">{run.error.message}</p>}
    </>
  );
}

/** Pinned at the bottom of the desktop sidebar on every page, and in the phone More sheet.
 *  `checkable` makes "N to check" open the notification flyout (desktop only). */
export function StatusBlock({ checkable = true }: { checkable?: boolean }) {
  const { status, run } = useStatus();
  const { setOpen } = useNoticesOpen();
  if (!status.data) return null;
  return (
    <section className="stbox" aria-label="Status">
      <Lines lines={statusLines(status.data)} onCheck={checkable ? () => setOpen(true) : undefined} />
      <RunButton st={status.data} run={run} />
    </section>
  );
}

/** One dot for the collapsed sidebar: the worst state, with the status lines as its tooltip and name. */
export function StatusDot() {
  const { status } = useStatus();
  if (!status.data) return null;
  const lines = statusLines(status.data);
  const label = `Status: ${lines.map((l) => l.text).join(", ")}`;
  return <span className={`dot ${worst(lines)}`} role="img" aria-label={label} title={label} />;
}

/** Phone top bar: a dot and a word; tapping opens the full status. */
export function StatusPill() {
  const { status, run } = useStatus();
  const [open, setOpen] = useState(false);
  if (!status.data) return null;
  const tone = worst(statusLines(status.data));
  const count = status.data.notifications.length;
  return (
    <>
      <button type="button" className="spill" aria-label="Status" onClick={() => setOpen(true)}>
        <span className={`dot ${tone}`} aria-hidden="true" />{count > 0 ? <>Check <span className="n">{count}</span></> : tone === "ok" ? "OK" : tone === "warn" ? "Check" : "Problem"}
      </button>
      {open && <Drawer title="Status" onClose={() => setOpen(false)}>
        <Lines lines={statusLines(status.data)} />
        <DrawerActions><RunButton st={status.data} run={run} /></DrawerActions>
        <NoticeList status={status.data} run={run} onNavigate={() => setOpen(false)} dismissAll />
      </Drawer>}
    </>
  );
}
