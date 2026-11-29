import { Seg } from "../ui";
import { Field, NumField, SettingsSection, type SectionProps } from "./Section";
import { SECTION_TITLES } from "./settingsForm";

export default function FeesSection({ f, set, errors, dirty }: SectionProps & { dirty?: boolean }) {
  return (
    <SettingsSection id="fees" title={SECTION_TITLES.fees} dirty={dirty} description="Charged on every paper trade and currency conversion, to match the real platform.">
      <NumField f={f} set={set} errors={errors} k="commission_per_trade" label="Commission per trade (CAD)" />
      <Field label="FX fee" error={errors.fx_fee_value}>
        {(a) => (
          <>
            <Seg label="FX fee type" value={f.fx_fee_kind} onChange={(fx_fee_kind) => set({ ...f, fx_fee_kind })}
              options={[{ value: "PCT", label: "Percent" }, { value: "FIXED", label: "Fixed amount" }]} />
            <input {...a} type="number" step="any" min="0" aria-label="FX fee value" value={f.fx_fee_value}
              onChange={(e) => set({ ...f, fx_fee_value: e.target.value })} />
            <span className="muted" data-testid="fx-suffix">{f.fx_fee_kind === "PCT" ? "%" : "CAD"}</span>
          </>
        )}
      </Field>
    </SettingsSection>
  );
}
