import { useState } from "react";
import { useQueries } from "@tanstack/react-query";
import { getReplay, type ReplayRow } from "../../api";
import { cadWhole, pctPoints } from "../../format";
import LineChart from "../LineChart";
import { Rules } from "./ReplayRun";
import { differences, samePeriod, sharedBuyAndHold, toLines } from "./compare";
import { BUSY, dash, measureRows, settingRows, tone, useListNames } from "./replayText";

type Measure = "pct" | "cad";
type Axis = "date" | "start";

function Switch<T extends string>({ label, value, options, onChange, disabled }: {
  label: string; value: T; options: [T, string][]; onChange(v: T): void; disabled?: T;
}) {
  return (
    <div className="seg inline" role="group" aria-label={label}>
      {options.map(([v, text]) => (
        <button key={v} type="button" aria-pressed={value === v} className={value === v ? "on" : undefined}
          disabled={disabled === v} onClick={() => onChange(v)}>{text}</button>
      ))}
    </div>
  );
}

const name = (r: ReplayRow) => r.strategy ?? "Deleted strategy";
const swatch = (i: number) => <span className="rp-swatch" aria-hidden="true" style={{ background: `var(--series-${(i % 6) + 1})` }} />;

function Measures({ runs }: { runs: ReplayRow[] }) {
  const invest = runs.every((r) => r.kind === "INVESTING");
  const cols = runs.map(measureRows);
  const shared = sharedBuyAndHold(runs);
  const bhRuns = !invest ? [] : shared ? [runs[0]] : runs;
  const bhValue = (label: string, r: ReplayRow) => {
    if (label === "Return") return dash(r.buy_and_hold?.return_pct, pctPoints);
    if (label === "Largest drop") return dash(r.buy_and_hold?.largest_drop_pct, pctPoints);
    return "—";
  };
  return (
    <div className="cmp-table-wrap">
      <table className="cmp-table" aria-label="Measures">
        <thead>
          <tr><td />{runs.map((r, i) => <th key={r.id} scope="col">{swatch(i)}{name(r)}</th>)}{bhRuns.map((r) => <th key={`bh-${r.id}`} scope="col">{shared ? "Buy-and-hold" : `Buy-and-hold (${name(r)})`}</th>)}</tr>
        </thead>
        <tbody>
          {cols[0].map(([label], row) => (
            <tr key={label}>
              <th scope="row">{label}</th>
              {cols.map((c, i) => <td key={runs[i].id}>{c[row][1]}</td>)}
              {bhRuns.map((r) => <td key={`bh-${r.id}`}>{bhValue(label, r)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const rulesKey = (r: ReplayRow) => (r.kind === "INVESTING" ? JSON.stringify(r.rules) : String(r.strategy_id));

function Settings({ runs }: { runs: ReplayRow[] }) {
  const listNames = useListNames();
  const cols = runs.map((r) => settingRows(r, listNames));
  const labels = [...new Set(cols.flatMap((c) => c.map(([label]) => label)))];
  const rows = labels.map((label) => ({ label, cells: cols.map((c) => c.find(([l]) => l === label)?.[1] ?? "—"), node: false }));
  rows.push({ label: "Rules", cells: runs.map(rulesKey), node: true });
  return (
    <div className="cmp-table-wrap">
      <table className="cmp-table" aria-label="Settings">
        <thead>
          <tr><td />{runs.map((r, i) => <th key={r.id} scope="col">{swatch(i)}{name(r)}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map(({ label, cells, node }) => {
            const diff = new Set(cells).size > 1;
            return (
              <tr key={label} className={diff ? "diff" : undefined}>
                <th scope="row">{label}{diff && <span className="sr-only"> (differs)</span>}</th>
                {cells.map((c, i) => (
                  <td key={runs[i].id} style={{ whiteSpace: "normal" }}>{node ? <Rules r={runs[i]} /> : c}</td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

interface Props { ids: number[]; onClear(): void }

/** Two or more replays of one kind side by side: numbers, one graph, measures and settings. */
export default function ReplayCompare({ ids, onClear }: Props) {
  const results = useQueries({
    queries: ids.map((id) => ({
      queryKey: ["replays", "one", id], queryFn: () => getReplay(id), retry: false,
      refetchInterval: (query: { state: { data?: ReplayRow } }) => (query.state.data && BUSY.has(query.state.data.status) ? 2000 : false),
    })),
  });
  const [axisPick, setAxis] = useState<Axis | null>(null);
  const [measurePick, setMeasure] = useState<Measure>("pct");

  const failed = results.find((q) => q.isError);
  const runs = results.flatMap((q) => (q.data ? [q.data] : []));
  const ready = runs.length === ids.length && runs.length > 0;
  const same = ready && samePeriod(runs);
  const cashDiffers = ready && differences(runs).includes("Different starting cash");
  const axis: Axis = axisPick ?? (same ? "date" : "start");
  const measure: Measure = cashDiffers ? "pct" : measurePick;
  const diffs = ready ? differences(runs) : [];

  return (
    <section aria-label="Comparison">
      <div style={{ display: "flex", gap: 12, alignItems: "baseline", justifyContent: "space-between" }}>
        <h2>Comparing {ids.length} replays</h2>
        <button type="button" className="link" onClick={onClear}>Clear</button>
      </div>
      {diffs.length > 0 && <p className="small muted">{diffs.join(", ")}</p>}
      {failed ? <p className="error" role="alert">Could not load the replays: {(failed.error as Error).message}</p>
        : !ready ? <p className="muted">Loading…</p> : (
          <>
            <div style={{ display: "flex", gap: 32, flexWrap: "wrap", margin: "8px 0" }}>
              {runs.map((r, i) => (
                <div key={r.id}>
                  <div className={`big ${tone(r.return_pct)}`}>{dash(r.return_pct, pctPoints)}</div>
                  <div className="small muted">{swatch(i)}{name(r)}</div>
                </div>
              ))}
              {runs[0].kind === "INVESTING" && (sharedBuyAndHold(runs) ? [runs[0]] : runs).map((r) => (
                <div key={`bh-${r.id}`}>
                  <div className="big">{dash(r.buy_and_hold?.return_pct, pctPoints)}</div>
                  <div className="small muted">{sharedBuyAndHold(runs) ? "Buy-and-hold" : `Buy-and-hold (${name(r)})`}</div>
                </div>
              ))}
            </div>
            <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
              <Switch<Measure> label="Graph shows" value={measure} onChange={setMeasure} disabled={cashDiffers ? "cad" : undefined}
                options={[["pct", "% return"], ["cad", "C$ value"]]} />
              <Switch<Axis> label="Graph starts" value={axis} onChange={setAxis} options={[["date", "By date"], ["start", "From start"]]} />
            </div>
            {cashDiffers && <p className="small muted">Starting cash differs, so values are shown as % return.</p>}
            <LineChart lines={toLines(runs, axis, measure)} xKind={axis === "date" ? "date" : "index"} zeroLine={measure === "pct"}
              yFormat={measure === "pct" ? (v) => pctPoints(String(v)) : cadWhole} label="Replays compared" legend />
            <h3>Measures</h3>
            <Measures runs={runs} />
            <h3>Settings</h3>
            <Settings runs={runs} />
          </>
        )}
    </section>
  );
}
