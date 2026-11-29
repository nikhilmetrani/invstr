import { NumField, SettingsSection, usable, type SectionProps } from "./Section";
import { SECTION_TITLES, sizingExample } from "./settingsForm";

export default function SizingSection({ f, set, errors, totalCad, dirty }: SectionProps & { totalCad?: number; dirty?: boolean }) {
  const p = { f, set, errors };
  const showExample = totalCad !== undefined && usable([f.risk_pct, f.concentration_pct, f.stop_pct], [errors.risk_pct, errors.concentration_pct, errors.stop_pct]);
  return (
    <SettingsSection id="sizing" title={SECTION_TITLES.sizing} dirty={dirty} description="How big each new position is. The smaller of the two limits wins.">
      <NumField {...p} k="risk_pct" label="Risk per trade" unit="%" help="Loss if the stop is hit" />
      <NumField {...p} k="concentration_pct" label="Most in one stock" unit="%" help="Concentration" />
      <NumField {...p} k="stop_pct" label="Stop" unit="% below" help="For buys without a strategy stop" />
      {showExample && <p className="set-ex">{sizingExample(totalCad, f)}</p>}
    </SettingsSection>
  );
}
