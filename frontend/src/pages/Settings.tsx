import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { getRuns, getSettings, putSettings, type AppSettings, type RunRow, type ThemeSetting } from "../api";
import { applyTheme } from "../theme";
import { dateTime, day } from "../format";
import PageHeader from "../components/PageHeader";
import { Button, Empty, Notice, SectionHead, Seg, Skeleton, Tag } from "../components/ui";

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
    <div className="two settings-grid">
      <section className="sec" aria-label="Look">
        <SectionHead title="Look" />
        <div className="fld" role="group" aria-label="Theme">
          <span>Theme</span>
          <span className="fld-ctl">{tick("theme")}
            <Seg label="Theme choice" value={theme} onChange={pickTheme}
              options={THEMES.map(([value, label]) => ({ value, label }))} />
          </span>
        </div>
      </section>
      <section className="sec" aria-label="IBKR and new accounts">
        <SectionHead title="IBKR and new accounts" />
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
      </section>
    </div>
  );
}

const TONE: Record<string, "up" | "warn" | "down"> = { OK: "up", PARTIAL: "warn", FAILED: "down" };

function RunLine({ r, earlier }: { r: RunRow; earlier?: RunRow[] }) {
  const [open, setOpen] = useState(false);
  const cells = (x: RunRow, sub: boolean) => (
    <tr key={x.id} className={sub ? "run-earlier" : undefined}>
      <td>{day(x.market_date)}
        {!sub && earlier && earlier.length > 0 && (
          <Button kind="quiet" size="sm" aria-expanded={open} onClick={() => setOpen(!open)}>
            {earlier.length} earlier {earlier.length === 1 ? "try" : "tries"}</Button>
        )}
      </td>
      <td className="mute">{dateTime(x.started_at)}</td>
      <td><Tag tone={TONE[x.status] ?? "neutral"}>{STATUS_TEXT[x.status] ?? x.status}</Tag></td>
      <td>{sourcesOf(x.sources)}</td>
      <td className={`wrap${sub ? " mute" : ""}`}>{x.message}</td>
    </tr>
  );
  return <>{cells(r, false)}{open && earlier?.map((x) => cells(x, true))}</>;
}

/** One row per market day (its latest run), the earlier tries of that day folded under it. */
function groupRuns(runs: RunRow[]): { final: RunRow; earlier: RunRow[] }[] {
  const byDay = new Map<string, RunRow[]>();
  for (const r of runs) byDay.set(r.market_date, [...(byDay.get(r.market_date) ?? []), r]);
  return [...byDay.values()]
    .map((g) => g.sort((a, b) => b.id - a.id))
    .sort((a, b) => (a[0].market_date < b[0].market_date ? 1 : a[0].market_date > b[0].market_date ? -1 : 0))
    .map(([final, ...earlier]) => ({ final, earlier }));
}

export default function Settings() {
  const settings = useQuery({ queryKey: ["settings"], queryFn: getSettings });
  const runs = useQuery({ queryKey: ["runs"], queryFn: getRuns, refetchInterval: 15_000 });

  const groups = runs.data ? groupRuns(runs.data) : [];
  return (
    <div>
      <PageHeader title="Settings" sub="Changes save as you make them." />
      {settings.isPending ? <Skeleton lines={4} />
        : settings.isError ? <Notice tone="bad" title="Could not load settings">{settings.error.message}</Notice>
        : <SettingsForm s={settings.data} />}

      <section className="sec all-sec" aria-label="Price updates">
        <SectionHead title="Price updates" />
        <p className="mute small">The app updates prices after each market close. Use Run now in the status panel to update right away.</p>
        {runs.isError && <Notice tone="bad" title="Could not load the price updates">{runs.error.message}</Notice>}
        {runs.data && runs.data.length === 0 && <Empty title="No updates yet">The first one runs after the next market close.</Empty>}
        {groups.length > 0 && (
          <div className="tbl-wrap">
            <table className="tbl">
              <thead><tr><th>Market day</th><th>Ran</th><th>Result</th><th>Source</th><th>Note</th></tr></thead>
              <tbody>{groups.map((g) => <RunLine key={g.final.id} r={g.final} earlier={g.earlier} />)}</tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
