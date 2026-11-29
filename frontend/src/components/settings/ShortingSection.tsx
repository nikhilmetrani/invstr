import { Field, NumField, SettingsSection, SwitchRow, usable, type SectionProps } from "./Section";
import { SECTION_TITLES, shortExample } from "./settingsForm";

export default function ShortingSection({ f, set, errors, day, dirty }: SectionProps & { day: boolean; dirty?: boolean }) {
  const p = { f, set, errors };
  const showExample = usable([f.short_margin_pct, f.borrow_fee_pct], [errors.short_margin_pct, errors.borrow_fee_pct]);
  return (
    <SettingsSection id="shorting" title={SECTION_TITLES.shorting} dirty={dirty}>
      <SwitchRow label="Allow short selling" on={f.short_enabled} onChange={(short_enabled) => set({ ...f, short_enabled })}
        help={f.short_enabled ? "You can short by hand, and short strategies trade here."
          : "Off. Short and Cover stay hidden on this account, and short strategies don't trade here."} />
      {f.short_enabled && (
        <>
          <NumField {...p} k="short_margin_pct" label="Extra margin" unit="% of short value" />
          <NumField {...p} k="borrow_fee_pct" label="Borrow fee" unit="% a year" />
          <NumField {...p} k="short_stop_pct" label="Short stop" unit="% above" />
          <Field label="Most in shorts" unit="% of value" help="Empty for no cap" error={errors.max_short_pct}>
            {(a) => (
              <input {...a} type="number" step="any" min="0" placeholder="No cap" value={f.max_short_pct ?? ""}
                onChange={(e) => set({ ...f, max_short_pct: e.target.value === "" ? null : e.target.value })} />
            )}
          </Field>
          {showExample && <p className="set-ex">{shortExample(f, day)}</p>}
        </>
      )}
    </SettingsSection>
  );
}
