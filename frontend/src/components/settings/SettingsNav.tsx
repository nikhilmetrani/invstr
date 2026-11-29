import { useEffect, useRef, type MouseEvent } from "react";
import { SECTION_TITLES, type SectionId } from "./settingsForm";

/** Shorter labels where the card title is long. */
const LABEL: Partial<Record<SectionId, string>> = { stocks: "Stocks" };

/** The section list beside the cards (a row of pills under 700px): each section's value, a dot when unsaved, the one in view marked. */
export default function SettingsNav({ sections, values, dirty, current, onGo }: {
  sections: SectionId[]; values: Partial<Record<SectionId, string>>; dirty: SectionId[]; current: SectionId;
  onGo: (id: SectionId) => void;
}) {
  const ref = useRef<HTMLElement>(null);
  // As pills (phones), keep the current one in the row's view.
  useEffect(() => {
    const nav = ref.current, a = nav?.querySelector<HTMLElement>('[aria-current="true"]');
    if (!nav || !a || nav.scrollWidth <= nav.clientWidth) return;
    if (a.offsetLeft < nav.scrollLeft || a.offsetLeft + a.offsetWidth > nav.scrollLeft + nav.clientWidth)
      nav.scrollLeft = a.offsetLeft - (nav.clientWidth - a.offsetWidth) / 2;
  }, [current]);
  const go = (id: SectionId) => (e: MouseEvent) => { e.preventDefault(); onGo(id); };
  return (
    <nav ref={ref} className="set-nav" aria-label="Sections">
      {sections.map((id) => {
        const unsaved = dirty.includes(id);
        return (
          <a key={id} href={`#${id}`} onClick={go(id)} aria-current={current === id ? "true" : undefined}
            data-dirty={unsaved ? "true" : undefined}
            className={[id === "cash" ? "sep" : "", id === "delete" ? "danger" : ""].filter(Boolean).join(" ") || undefined}>
            <span className="set-nav-l">{LABEL[id] ?? SECTION_TITLES[id]}{unsaved && <span className="sr-only"> (unsaved)</span>}</span>
            {values[id] && <span className="set-nav-v num">{values[id]}</span>}
          </a>
        );
      })}
    </nav>
  );
}
