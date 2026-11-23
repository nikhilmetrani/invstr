import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { getStatus, startRun, type AppStatus } from "../api";
import { ago, day, dateTime } from "../format";
import Drawer, { DrawerActions } from "./Drawer";
import Icon from "./Icon";

type Tone = "ok" | "warn" | "bad";
interface Line { tone: Tone; text: string; when: string }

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
  if (st.problems.length > 0)
    out.push({ tone: "warn", text: `${st.problems.length} ${st.problems.length === 1 ? "problem" : "problems"}`, when: "" });
  return out;
}

const worst = (lines: Line[]): Tone =>
  lines.some((l) => l.tone === "bad") ? "bad" : lines.some((l) => l.tone === "warn") ? "warn" : "ok";

function useStatus() {
  const qc = useQueryClient();
  const status = useQuery({
    queryKey: ["status"], queryFn: getStatus,
    refetchInterval: (q) => (q.state.data?.running ? 3_000 : 30_000),
  });
  const run = useMutation({
    mutationFn: startRun,
    onSettled: () => { for (const k of ["status", "runs", "dashboard", "history"]) void qc.invalidateQueries({ queryKey: [k] }); },
  });
  return { status, run };
}

function Lines({ lines }: { lines: Line[] }) {
  return (
    <ul className="plain st-lines">
      {lines.map((l) => (
        <li key={l.text} className="st">
          <span className={`dot ${l.tone}`} aria-hidden="true" />
          <span className="st-text">{l.text}</span>
          {l.when && <small>{l.when}</small>}
        </li>
      ))}
    </ul>
  );
}

function Body({ st, run, problems }: { st: AppStatus; run: ReturnType<typeof useStatus>["run"]; problems: boolean }) {
  const btn = (
    <button type="button" className="st-run" disabled={run.isPending || st.running} onClick={() => run.mutate()}>
      <Icon name="refresh" />{st.running ? "Updating…" : "Run now"}
    </button>
  );
  return (
    <>
      <Lines lines={statusLines(st)} />
      {problems && st.problems.length > 0 && (
        <ul className="st-problems">{st.problems.map((p) => <li key={p}>{p}</li>)}</ul>
      )}
      {problems ? <DrawerActions>{btn}</DrawerActions> : btn}
      {run.isError && <p className="error small" role="alert">{run.error.message}</p>}
    </>
  );
}

/** Pinned at the bottom of the desktop sidebar on every page. */
export function StatusBlock() {
  const { status, run } = useStatus();
  if (!status.data) return null;
  return <section className="stbox" aria-label="Status"><Body st={status.data} run={run} problems={false} /></section>;
}

/** Phone top bar: a dot and a word; tapping opens the full status. */
export function StatusPill() {
  const { status, run } = useStatus();
  const [open, setOpen] = useState(false);
  if (!status.data) return null;
  const tone = worst(statusLines(status.data));
  return (
    <>
      <button type="button" className="spill" aria-label="Status" onClick={() => setOpen(true)}>
        <span className={`dot ${tone}`} aria-hidden="true" />{tone === "ok" ? "OK" : tone === "warn" ? "Check" : "Problem"}
      </button>
      {open && <Drawer title="Status" onClose={() => setOpen(false)}><Body st={status.data} run={run} problems /></Drawer>}
    </>
  );
}
