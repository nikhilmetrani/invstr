import type { Watchlist } from "../../api";
import StocksSetting from "../StocksSetting";
import { FieldError, SettingsSection, type SectionProps } from "./Section";
import { SECTION_TITLES } from "./settingsForm";

export default function StocksSection({ f, set, errors, lists, todayPicks, dirty }: SectionProps & {
  lists: Watchlist[]; todayPicks?: string[]; dirty?: boolean;
}) {
  return (
    <SettingsSection id="stocks" title={SECTION_TITLES.stocks} dirty={dirty}
      description="Strategies on this account only buy stocks from these sources. Selling and the stocks you hold aren't limited.">
      <StocksSetting kind="account" hideHeading lists={lists} value={f} onChange={(v) => set({ ...f, ...v })} todayPicks={todayPicks} />
      <FieldError id="stocks-scan-markets-err" message={errors.scan_markets} />
      <FieldError id="stocks-scan-top-n-err" message={errors.scan_top_n} />
    </SettingsSection>
  );
}
