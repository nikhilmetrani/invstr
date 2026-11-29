import type { AccountKind } from "../../api";
import MultiPick from "../MultiPick";
import { Button, Tag } from "../ui";
import { SettingsSection, SwitchRow, type SectionProps } from "./Section";
import { SECTION_TITLES } from "./settingsForm";

export interface StrategyRow { id: number; name: string; text: string; direction: "LONG" | "SHORT" }

/** `strategies` are the non-archived ones of the account's kind; assigned archived ids stay in `strategy_ids` untouched. */
export default function StrategiesSection({ f, set, kind, strategies, dirty }: SectionProps & {
  kind: AccountKind; strategies: StrategyRow[]; dirty?: boolean;
}) {
  const day = kind === "DAY";
  const listed = strategies.filter((s) => f.strategy_ids.includes(s.id));
  const toggle = (id: number, on: boolean) =>
    set({ ...f, strategy_ids: on ? (f.strategy_ids.includes(id) ? f.strategy_ids : [...f.strategy_ids, id]) : f.strategy_ids.filter((x) => x !== id) });
  return (
    <SettingsSection id="strategies" title={SECTION_TITLES.strategies} dirty={dirty}
      description={day
        ? "Only day-trading strategies can run here. With automatic trading on, they place their own orders."
        : "Signals from these strategies show on Home. With automatic trading on, the daily run places their orders itself."}>
      {listed.length === 0 ? <p className="muted">No strategies assigned.</p> : (
        <ul className="set-strats">
          {listed.map((s) => (
            <li key={s.id}>
              <div>
                <b>{s.name}</b>
                {s.direction === "SHORT" && <Tag tone="down">Short</Tag>}
                {s.direction === "SHORT" && !f.short_enabled && <a href="#shorting" className="tag-link"><Tag tone="warn">Shorting is off</Tag></a>}
                <span className="help">{s.text}</span>
              </div>
              <Button size="sm" kind="quiet" aria-label={`Remove ${s.name}`} onClick={() => toggle(s.id, false)}>Remove</Button>
            </li>
          ))}
        </ul>
      )}
      <MultiPick label="Add strategies" trigger="button" noun="strategies"
        items={strategies.map((s) => ({ id: s.id, label: s.name, detail: s.text }))}
        selected={f.strategy_ids} onToggle={toggle} />
      <SwitchRow label="Trade signals automatically" on={f.auto_trade} onChange={(auto_trade) => set({ ...f, auto_trade })}
        help={day ? "Strategies place their own bracket orders during the session."
          : "Each daily run sells, then buys and shorts, as market orders for the next open."} />
    </SettingsSection>
  );
}
