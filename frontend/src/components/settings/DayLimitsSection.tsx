import DayLimitsFields, { type DayLimits } from "../DayLimitsFields";
import { FieldError, SettingsSection, usable } from "./Section";
import { SECTION_TITLES, dayExample } from "./settingsForm";

export default function DayLimitsSection({ limits, setLimits, error, totalCad, dirty }: {
  limits: DayLimits; setLimits: (l: DayLimits) => void; error?: string | null; totalCad?: number; dirty?: boolean;
}) {
  const showExample = totalCad !== undefined && !error && usable([limits.lossValue, limits.sizePct, limits.open, limits.trades]);
  return (
    <SettingsSection id="limits" title={SECTION_TITLES.limits} dirty={dirty} description="Guard rails for each session. When one is hit, no new entries are made that day.">
      <FieldError id="limits-err" message={error ?? undefined} />
      <DayLimitsFields value={limits} onChange={setLimits} hideHeading />
      {showExample && <p className="set-ex">{dayExample(totalCad, limits)}</p>}
    </SettingsSection>
  );
}
