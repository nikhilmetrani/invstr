import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { getRuns, getSettings, putSettings, startRun, type AppSettings } from "../api";

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
type Form = { risk_pct: string; concentration_pct: string; commission_per_trade: string; relogin_weekday: string };

const sourcesOf = (s: unknown): string =>
  Array.isArray(s) ? [...new Set(s.map((x: { source: string }) => x.source))].join(", ") : "";

function SettingsForm({ s }: { s: AppSettings }) {
  const qc = useQueryClient();
  const [f, setF] = useState<Form>({
    risk_pct: s.risk_pct, concentration_pct: s.concentration_pct,
    commission_per_trade: s.commission_per_trade, relogin_weekday: String(s.relogin_weekday),
  });
  const save = useMutation({
    mutationFn: () => putSettings({ ...f, relogin_weekday: Number(f.relogin_weekday) }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["settings"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
  const set = (k: keyof Form) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  return (
    <form onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      <div className="form-grid">
        <label>Risk per trade (%) <input aria-label="Risk per trade (%)" value={f.risk_pct} onChange={set("risk_pct")} /></label>
        <label>Concentration cap (%) <input aria-label="Concentration cap (%)" value={f.concentration_pct} onChange={set("concentration_pct")} /></label>
        <label>Commission per trade (CAD) <input aria-label="Commission per trade (CAD)" value={f.commission_per_trade} onChange={set("commission_per_trade")} /></label>
        <label>IBKR re-login day{" "}
          <select value={f.relogin_weekday} onChange={set("relogin_weekday")}>
            {DAYS.map((d, i) => <option key={d} value={i}>{d}</option>)}
          </select>
        </label>
      </div>
      <button className="primary" type="submit" disabled={save.isPending}>Save</button>
      {save.isError && <p className="error" role="alert">{save.error.message}</p>}
      {save.isSuccess && <p className="muted">Saved.</p>}
    </form>
  );
}

export default function Settings() {
  const qc = useQueryClient();
  const settings = useQuery({ queryKey: ["settings"], queryFn: getSettings });
  const runs = useQuery({ queryKey: ["runs"], queryFn: getRuns, refetchInterval: 15_000 });
  const run = useMutation({ mutationFn: startRun, onSettled: () => {
    for (const k of ["runs", "dashboard", "account"]) qc.invalidateQueries({ queryKey: [k] });
  } });

  return (
    <div>
      <h2>Settings</h2>
      {settings.isPending ? <p className="muted">Loading…</p>
        : settings.isError ? <p className="error" role="alert">Could not load settings: {settings.error.message}</p>
        : <SettingsForm key={settings.dataUpdatedAt} s={settings.data} />}

      <h3>Data run</h3>
      <button className="primary" disabled={run.isPending} onClick={() => run.mutate()}>Run now</button>
      {run.isError && <p className="error">{run.error.message}</p>}
      {run.isSuccess && <p className="muted">Run started.</p>}

      <h3>Last runs</h3>
      {runs.isError && <p className="error">{runs.error.message}</p>}
      <div className="scroll">
        <table>
          <thead><tr><th>Market date</th><th>Started</th><th>Status</th><th>Source</th><th>Message</th></tr></thead>
          <tbody>
            {(runs.data ?? []).map((r) => (
              <tr key={r.id}>
                <td>{r.market_date}</td><td>{r.started_at}</td><td>{r.status}</td>
                <td>{sourcesOf(r.sources)}</td><td>{r.message}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
