import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { getRuns, getSettings, putSettings, type AppSettings, type ThemeSetting } from "../api";
import { applyTheme } from "../theme";
import { dateTime, day } from "../format";
import PageHeader from "../components/PageHeader";

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const THEMES: [ThemeSetting, string][] = [["light", "Light"], ["dark", "Dark"], ["auto", "Auto"]];
const SOURCE_NAMES: Record<string, string> = { ibkr: "IBKR", yahoo: "Yahoo" };
const STATUS_TEXT: Record<string, string> = { OK: "OK", PARTIAL: "Incomplete", FAILED: "Failed" };

const sourcesOf = (s: unknown): string =>
  Array.isArray(s)
    ? [...new Set(s.map((x: { source: string }) => SOURCE_NAMES[x.source.toLowerCase()] ?? x.source))].join(", ")
    : "";

type Field = "theme" | "relogin_weekday" | "starting_cash_cad";

/** Every change saves itself; a small "Saved" shows next to the field that was saved. */
function SettingsForm({ s }: { s: AppSettings }) {
  const qc = useQueryClient();
  const [theme, setTheme] = useState<ThemeSetting>(s.theme);
  const [weekday, setWeekday] = useState(String(s.relogin_weekday));
  const [startCash, setStartCash] = useState(s.starting_cash_cad);
  const [saved, setSaved] = useState<Field | null>(null);
  const save = useMutation({
    mutationFn: ({ body }: { field: Field; body: Partial<Record<Field, string | number>> }) => putSettings(body),
    onMutate: () => setSaved(null),
    onSuccess: (_r, { field }) => { setSaved(field); void qc.invalidateQueries({ queryKey: ["settings"] }); },
  });
  const tick = (f: Field) => (saved === f && !save.isPending ? <span className="saved">Saved</span> : null);

  const pickTheme = (t: ThemeSetting) => {
    setTheme(t);
    applyTheme(t);
    save.mutate({ field: "theme", body: { theme: t } });
  };
  const saveCash = () => {
    const v = startCash.trim();
    if (v === s.starting_cash_cad || v === "" || !(Number(v) > 0)) return;
    save.mutate({ field: "starting_cash_cad", body: { starting_cash_cad: v } });
  };
  return (
    <div>
      <div className="fld" role="group" aria-label="Theme">
        <span>Theme</span>
        <span className="fld-ctl">{tick("theme")}
          <span className="seg inline" style={{ margin: 0 }}>
            {THEMES.map(([k, label]) => (
              <button key={k} type="button" className={theme === k ? "on" : ""} aria-pressed={theme === k}
                onClick={() => pickTheme(k)}>{label}</button>
            ))}
          </span>
        </span>
      </div>
      <label className="fld">
        <span>IBKR re-login day
          <span className="help">IB Gateway needs a fresh login once a week. The status shows a warning the day before.</span>
        </span>
        <span className="fld-ctl">{tick("relogin_weekday")}
          <select value={weekday} onChange={(e) => {
            setWeekday(e.target.value);
            save.mutate({ field: "relogin_weekday", body: { relogin_weekday: Number(e.target.value) } });
          }}>
            {DAYS.map((d, i) => <option key={d} value={i}>{d}</option>)}
          </select>
        </span>
      </label>
      <label className="fld">
        <span>Starting cash for new accounts
          <span className="help">In CAD. You can give each account a different amount when you create it.</span>
        </span>
        <span className="fld-ctl">{tick("starting_cash_cad")}
          <input type="number" step="any" min="0" aria-label="Starting cash for new accounts" value={startCash}
            onChange={(e) => setStartCash(e.target.value)} onBlur={saveCash}
            onKeyDown={(e) => { if (e.key === "Enter") saveCash(); }} />
        </span>
      </label>
      {save.isError && <p className="error" role="alert">Not saved: {save.error.message}</p>}
    </div>
  );
}

export default function Settings() {
  const settings = useQuery({ queryKey: ["settings"], queryFn: getSettings });
  const runs = useQuery({ queryKey: ["runs"], queryFn: getRuns, refetchInterval: 15_000 });

  return (
    <div>
      <PageHeader title="Settings" sub="Changes save as you make them." />
      {settings.isPending ? <p className="muted">Loading…</p>
        : settings.isError ? <p className="error" role="alert">Could not load settings: {settings.error.message}</p>
        : <SettingsForm s={settings.data} />}

      <h3>Price updates</h3>
      <p className="muted small">The app updates prices after each market close. Use Run now in the status panel to update right away.</p>
      {runs.isError && <p className="error">{runs.error.message}</p>}
      {runs.data && runs.data.length === 0 && <p className="muted">No updates yet.</p>}
      {runs.data && runs.data.length > 0 && (
        <div className="scroll">
          <table>
            <thead><tr><th>Market day</th><th>Ran</th><th>Result</th><th>Source</th><th>Note</th></tr></thead>
            <tbody>
              {runs.data.map((r) => (
                <tr key={r.id}>
                  <td>{day(r.market_date)}</td><td>{dateTime(r.started_at)}</td>
                  <td><span className={`dot ${r.status === "OK" ? "ok" : r.status === "FAILED" ? "bad" : "warn"}`} />{" "}
                    {STATUS_TEXT[r.status] ?? r.status}</td>
                  <td>{sourcesOf(r.sources)}</td><td className="muted">{r.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
