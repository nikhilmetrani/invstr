import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { getRuns, getSettings, putSettings, startRun, type AppSettings, type ThemeSetting } from "../api";
import { applyTheme } from "../theme";

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
type Form = { relogin_weekday: string; starting_cash_cad: string; theme: ThemeSetting };
const THEMES: [ThemeSetting, string][] = [["auto", "Auto"], ["light", "Light"], ["dark", "Dark"]];

const sourcesOf = (s: unknown): string =>
  Array.isArray(s) ? [...new Set(s.map((x: { source: string }) => x.source))].join(", ") : "";

function SettingsForm({ s }: { s: AppSettings }) {
  const qc = useQueryClient();
  const [f, setF] = useState<Form>({
    relogin_weekday: String(s.relogin_weekday), starting_cash_cad: s.starting_cash_cad, theme: s.theme,
  });
  const save = useMutation({
    mutationFn: () => putSettings({
      relogin_weekday: Number(f.relogin_weekday), starting_cash_cad: f.starting_cash_cad, theme: f.theme,
    }),
    onSuccess: (saved) => { applyTheme(saved.theme ?? f.theme); qc.invalidateQueries({ queryKey: ["settings"] }); },
  });
  return (
    <form onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      <div className="fld" role="group" aria-label="Theme">
        <span>Theme</span>
        <span className="seg" style={{ margin: 0 }}>
          {THEMES.map(([k, label]) => (
            <button key={k} type="button" className={f.theme === k ? "on" : ""} aria-pressed={f.theme === k}
              onClick={() => setF({ ...f, theme: k })}>{label}</button>
          ))}
        </span>
      </div>
      <label className="fld">IBKR re-login day
        <select value={f.relogin_weekday} onChange={(e) => setF({ ...f, relogin_weekday: e.target.value })}>
          {DAYS.map((d, i) => <option key={d} value={i}>{d}</option>)}
        </select>
      </label>
      <label className="fld">Default starting cash for new accounts (CAD)
        <input type="number" step="any" min="0" value={f.starting_cash_cad}
          onChange={(e) => setF({ ...f, starting_cash_cad: e.target.value })} />
      </label>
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
    for (const k of ["runs", "dashboard"]) qc.invalidateQueries({ queryKey: [k] });
  } });

  return (
    <div>
      <h2>Settings</h2>
      {settings.isPending ? <p className="muted">Loading…</p>
        : settings.isError ? <p className="error" role="alert">Could not load settings: {settings.error.message}</p>
        : <SettingsForm s={settings.data} />}

      <h3>Data run</h3>
      <button className="primary" disabled={run.isPending} onClick={() => run.mutate()}>Run now</button>
      {run.isError && <p className="error">{run.error.message}</p>}
      {run.isSuccess && <p className="muted">Run started.</p>}

      <h3>Last runs</h3>
      {runs.isError && <p className="error">{runs.error.message}</p>}
      <div className="scroll card">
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
