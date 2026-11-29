import type { DaySettings, DaySettingsBody } from "../api";
import { Seg } from "./ui";

/** A day account's limits as typed strings until Save (spec 3.5). */
export interface DayLimits {
  lossKind: "CAD" | "PCT"; lossValue: string; alsoSell: boolean; trades: string; open: string;
  sizePct: string; noBuys: string; slippage: string; sellAtClose: boolean;
}

export const DEFAULT_LIMITS: DayLimits = {
  lossKind: "PCT", lossValue: "2", alsoSell: false, trades: "10", open: "5",
  sizePct: "25", noBuys: "15:30", slippage: "0.05", sellAtClose: true,
};

export const limitsFrom = (d: DaySettings): DayLimits => ({
  lossKind: d.max_daily_loss_kind, lossValue: d.max_daily_loss_value, alsoSell: d.also_sell_on_loss_limit,
  trades: String(d.max_trades_per_day), open: String(d.max_open_positions), sizePct: d.max_position_pct,
  noBuys: d.no_buys_after, slippage: d.slippage_pct, sellAtClose: d.sell_at_close,
});

export const limitsBody = (l: DayLimits): DaySettingsBody => ({
  max_daily_loss_kind: l.lossKind, max_daily_loss_value: l.lossValue, also_sell_on_loss_limit: l.alsoSell,
  max_trades_per_day: Number(l.trades), max_open_positions: Number(l.open), max_position_pct: l.sizePct,
  no_buys_after: l.noBuys, slippage_pct: l.slippage, sell_at_close: l.sellAtClose,
});

export function validateLimits(l: DayLimits): string | null {
  const v = Number(l.lossValue);
  if (l.lossValue.trim() === "" || !(v > 0) || (l.lossKind === "PCT" && v > 100)) return "Max daily loss must be above 0 (at most 100 for a percentage)";
  if (!/^\d+$/.test(l.trades) || Number(l.trades) < 1) return "Max trades per day must be a whole number of at least 1";
  if (!/^\d+$/.test(l.open) || Number(l.open) < 1) return "Max open positions must be a whole number of at least 1";
  const size = Number(l.sizePct);
  if (l.sizePct.trim() === "" || !(size > 0 && size <= 100)) return "Max size per position must be above 0 and at most 100%";
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(l.noBuys)) return "No new entries after must look like 15:30";
  const slip = Number(l.slippage);
  if (l.slippage.trim() === "" || !(slip >= 0 && slip < 100)) return "Slippage must be from 0 to under 100%";
  return null;
}

export default function DayLimitsFields({ value: l, onChange, hideHeading = false }: {
  value: DayLimits; onChange: (l: DayLimits) => void; /** The Day limits card has its own title. */ hideHeading?: boolean;
}) {
  const set = (patch: Partial<DayLimits>) => onChange({ ...l, ...patch });
  return (
    <div role="group" aria-label="Day trading limits">
      {!hideHeading && <h4>Day trading limits</h4>}
      <h5 className="fld-sub">Loss</h5>
      <div className="fld" role="group" aria-label="Max daily loss">
        <span>Max daily loss</span>
        <span className="row" style={{ margin: 0, flexWrap: "nowrap" }}>
          <Seg label="Max daily loss unit" value={l.lossKind} onChange={(lossKind) => set({ lossKind })}
            options={[{ value: "CAD", label: "CAD" }, { value: "PCT", label: "%" }]} />
          <input type="number" step="any" min="0" aria-label="Max daily loss value" value={l.lossValue} onChange={(e) => set({ lossValue: e.target.value })} />
        </span>
      </div>
      <div className="fld">
        <span>When the limit is hit</span>
        <label><input type="checkbox" checked={l.alsoSell} onChange={(e) => set({ alsoSell: e.target.checked })} /> Also close everything</label>
      </div>
      <h5 className="fld-sub">Size</h5>
      <label className="fld">Max trades per day
        <input type="number" min="1" step="1" value={l.trades} onChange={(e) => set({ trades: e.target.value })} /></label>
      <label className="fld">Max open positions
        <input type="number" min="1" step="1" value={l.open} onChange={(e) => set({ open: e.target.value })} /></label>
      <label className="fld">Max size per position, %
        <input type="number" min="0" step="any" value={l.sizePct} onChange={(e) => set({ sizePct: e.target.value })} /></label>
      <h5 className="fld-sub">Timing and fills</h5>
      <label className="fld">No new entries after
        <input type="text" placeholder="15:30" value={l.noBuys} onChange={(e) => set({ noBuys: e.target.value })} /></label>
      <label className="fld">Slippage, %
        <input type="number" min="0" step="any" value={l.slippage} onChange={(e) => set({ slippage: e.target.value })} /></label>
      <div className="fld">
        <span>At the close</span>
        <label><input type="checkbox" checked={l.sellAtClose} onChange={(e) => set({ sellAtClose: e.target.checked })} /> Flatten at close</label>
      </div>
      <p className="note">Changes to flatten at close apply from the next close. Cash only, no margin.</p>
    </div>
  );
}
