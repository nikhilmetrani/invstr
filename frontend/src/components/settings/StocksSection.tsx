import type { Watchlist } from "../../api";
import StocksSetting from "../StocksSetting";
import { FieldError, SettingsSection, type SectionProps } from "./Section";
import { SECTION_TITLES } from "./settingsForm";

/** `lists` undefined: still loading (or `listsError`); the card itself stays the same node either way. */
export default function StocksSection({ f, set, errors, lists, listsError, todayPicks, dirty }: SectionProps & {
  lists?: Watchlist[]; listsError?: string; todayPicks?: string[]; dirty?: boolean;
}) {
  return (
    <SettingsSection id="stocks" title={SECTION_TITLES.stocks} dirty={dirty}
      description="Strategies on this account only buy stocks from these sources. Selling and the stocks you hold aren't limited.">
      {lists ? <StocksSetting kind="account" hideHeading lists={lists} value={f} onChange={(v) => set({ ...f, ...v })} todayPicks={todayPicks} />
        : listsError ? <p className="error" role="alert">Could not load watchlists: {listsError}</p>
        : <p className="muted">Loading stocks…</p>}
      <FieldError id="stocks-scan-markets-err" message={errors.scan_markets} />
      <FieldError id="stocks-scan-top-n-err" message={errors.scan_top_n} />
    </SettingsSection>
  );
}
