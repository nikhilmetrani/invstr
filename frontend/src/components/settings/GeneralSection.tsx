import { Field, SettingsSection, type SectionProps } from "./Section";
import { SECTION_TITLES } from "./settingsForm";

export default function GeneralSection({ f, set, errors, dirty }: SectionProps & { dirty?: boolean }) {
  return (
    <SettingsSection id="general" title={SECTION_TITLES.general} dirty={dirty}
      description="The name shows in the account switcher. The platform is only a reminder of where the real account lives.">
      <Field label="Name" error={errors.name}>
        {(a) => <input {...a} type="text" className="txt" value={f.name} onChange={(e) => set({ ...f, name: e.target.value })} />}
      </Field>
      <Field label="Platform" error={errors.platform}>
        {(a) => <input {...a} type="text" className="txt" value={f.platform} onChange={(e) => set({ ...f, platform: e.target.value })} />}
      </Field>
    </SettingsSection>
  );
}
