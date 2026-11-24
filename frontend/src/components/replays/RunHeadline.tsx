import type { Ccy } from "../../format";
import { gainIn, pctPoints, wholeIn } from "../../format";
import type { ReplayRow, ReplaySide } from "../../api";
import { BUSY, dash, tone, type Side } from "./replayText";

const LABELS: [Side, string][] = [["COMBINED", "Combined C$"], ["CAD", "CAD"], ["USD", "USD"]];

/** Whether the switch can show this side: Combined always, a currency only when the replay used it. */
export const sideUsable = (r: ReplayRow, side: Side) => side === "COMBINED" || Boolean(r.sides?.[side].used);

/** "$61,066 CAD" or "US$61,066": the end value, naming C$ since a bare "$" could be either. */
const endText = (v: string, ccy: Ccy) => (ccy === "CAD" ? `${wholeIn(v, ccy)} CAD` : wholeIn(v, ccy));

function Big({ label, value, toneOf, under }: { label: string; value: string; toneOf: string | null | undefined; under: string }) {
  return (
    <div>
      <div className={`big ${tone(toneOf ?? null)}`}>{value}</div>
      <div className="small">{under}</div>
      <div className="small muted">{label}</div>
    </div>
  );
}

/** Money that moved into or out of a side after the first day, when there was any. */
const moved = (v: string | undefined) => (v != null && Number(v) > 0 ? v : null);

/** A side's line under the big number: "+8.1% of US$42,269 put in · US$25,000 + US$17,269 converted in → US$45,711";
 * money moved out adds "· $17,269 moved to USD"; the flow parts appear only when there was such money. */
function sideUnder(s: ReplaySide, ccy: Ccy): string {
  const into = moved(s.moved_in);
  const out = moved(s.moved_out);
  const putIn = into ? ` of ${wholeIn((Number(s.start_value) + Number(into)).toFixed(2), ccy)} put in` : "";
  const start = into ? `${wholeIn(s.start_value, ccy)} + ${wholeIn(into, ccy)} converted in` : wholeIn(s.start_value, ccy);
  const away = out ? ` · ${wholeIn(out, ccy)} moved to ${ccy === "CAD" ? "USD" : "CAD"}` : "";
  return `${dash(s.pct, pctPoints)}${putIn} · ${start}${away} → ${endText(s.end_value, ccy)}`;
}

/** The Combined C$ · CAD · USD switch (top right of the run heading); it also drives the graph. */
export function SideSwitch({ replay: r, side, onSide }: { replay: ReplayRow; side: Side; onSide(s: Side): void }) {
  if (BUSY.has(r.status)) return null;
  return (
    <div className="seg inline" role="group" aria-label="Show returns in">
      {LABELS.map(([v, text]) => {
        const ok = sideUsable(r, v);
        return (
          <button key={v} type="button" aria-pressed={side === v} className={side === v ? "on" : undefined}
            disabled={!ok} title={ok ? undefined : "Not used in this replay"} onClick={() => onSide(v)}>{text}</button>
        );
      })}
    </div>
  );
}

/** The replay's gain in dollars, big, with its % and start to end value under it, for the chosen currency. */
export default function RunHeadline({ replay: r, side }: { replay: ReplayRow; side: Side }) {
  const invest = r.kind === "INVESTING";
  const bh = r.buy_and_hold;
  const s: ReplaySide | null = side === "COMBINED" ? null : r.sides?.[side] ?? null;
  const ccy: Ccy = side === "USD" ? "USD" : "CAD";
  const startCad = r.start_value_cad == null ? "—" : wholeIn(r.start_value_cad, "CAD");
  const run = s
    ? { big: gainIn(s.gain, ccy), tone: s.gain, under: sideUnder(s, ccy) }
    : {
      big: r.gain_cad == null ? "—" : gainIn(r.gain_cad, "CAD"), tone: r.gain_cad,
      under: `${dash(r.return_pct, pctPoints)} · ${startCad} → ${r.end_value_cad == null ? "—" : endText(r.end_value_cad, "CAD")}`,
    };
  const sideBh = s?.buy_and_hold ?? null;
  const bhLabel = side === "COMBINED" ? "Buy-and-hold" : `Buy-and-hold · ${side} stocks`;
  return (
    <div style={{ display: "flex", gap: 32, flexWrap: "wrap", margin: "8px 0" }}>
      <Big label="Replay" value={run.big} toneOf={run.tone} under={run.under} />
      {invest && side === "COMBINED" && (bh?.gain_cad != null
        ? <Big label={bhLabel} value={gainIn(bh.gain_cad, "CAD")} toneOf={bh.gain_cad}
            under={`${dash(bh.return_pct, pctPoints)} · ${startCad} → ${bh.end_value_cad == null ? "—" : endText(bh.end_value_cad, "CAD")}`} />
        : <div><div className="big">{dash(bh?.return_pct, pctPoints)}</div><div className="small muted">{bhLabel}</div></div>)}
      {invest && s && (sideBh
        ? <Big label={bhLabel} value={gainIn(sideBh.gain, ccy)} toneOf={sideBh.gain} under={dash(sideBh.pct, pctPoints)} />
        : <div><div className="big">—</div><div className="small muted">{bhLabel}</div></div>)}
    </div>
  );
}
