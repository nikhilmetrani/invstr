import { useEffect, useState, type ReactNode } from "react";
import { Tabs } from "../ui";

export type HomeTab = "open" | "next" | "activity" | "trades" | "scan";
const TABS: HomeTab[] = ["open", "next", "activity", "trades", "scan"];
const LABEL: Record<HomeTab, string> = { open: "Open", next: "Next up", activity: "Activity", trades: "Trades", scan: "Scan" };
const key = (accountId: number) => `invstr.homeTab.${accountId}`;

function readTab(accountId: number): HomeTab | null {
  try {
    const v = localStorage.getItem(key(accountId));
    return TABS.includes(v as HomeTab) ? (v as HomeTab) : null;
  } catch { return null; }
}
function writeTab(accountId: number, v: HomeTab): void {
  try { localStorage.setItem(key(accountId), v); } catch { /* storage unavailable */ }
}

/** The tab an account home opens on: the last one used on that account, else Next up when something waits, else
 *  Open. `force` (a #holding link) wins over both. The choice waits for `ready` (the counts loaded); until then
 *  it is Open. Home remounts the page per account (`key={id}`), so this runs fresh for each account. */
export function useHomeTab(accountId: number, nextCount: number, force: HomeTab | null, ready: boolean) {
  const [tab, setTab] = useState<HomeTab | null>(() => force ?? readTab(accountId));
  // Picked at render time once the counts are in, so a wrong tab never flashes.
  if (tab == null && ready) setTab(force ?? (nextCount > 0 ? "next" : "open"));
  useEffect(() => { if (force) setTab(force); }, [force]);
  const choose = (v: HomeTab) => { setTab(v); writeTab(accountId, v); };
  return [tab ?? "open", choose] as const;
}

export interface TabInfo { count?: number; warn?: string | null }

/** One row of tabs under the account's chart, then the chosen tab's content. */
export default function HomeTabs({ value, onChange, info, children }: {
  value: HomeTab; onChange: (v: HomeTab) => void;
  info: Partial<Record<HomeTab, TabInfo>>; children: ReactNode;
}) {
  const label = (t: HomeTab) => {
    const i = info[t];
    return <>{LABEL[t]}{i?.count != null && <> <span className="faint">{i.count}</span></>}
      {i?.warn && <span className="tab-warn" role="img" aria-label={i.warn} title={i.warn}>!</span>}</>;
  };
  return (
    <section className="home-tabs" aria-label="Account sections">
      <Tabs label="Account sections" value={value} onChange={onChange} idPrefix="home-tab"
        tabs={TABS.map((t) => ({ value: t, label: label(t) }))} />
      <div className="home-tab-panel" role="tabpanel" id={`home-tab-panel-${value}`} aria-labelledby={`home-tab-${value}`}>
        {children}
      </div>
    </section>
  );
}
