import type { ReactNode } from "react";
import { Button } from "../ui";
import { SECTION_TITLES, type SectionId } from "./settingsForm";

/** The new-account page's "Everything else" lines: one per group with its value and Change; an open group shows
 *  its settings card (from `card`) with Done. A group in `changed` keeps a dot either way. */
export default function CopyGroups({ sections, values, changed, open, onOpen, onDone, card }: {
  sections: SectionId[]; values: Partial<Record<SectionId, string>>; changed: SectionId[]; open: Set<SectionId>;
  onOpen: (id: SectionId) => void; onDone: (id: SectionId) => void; card: (id: SectionId) => ReactNode;
}) {
  return (
    <ul className="copy-lines" aria-label="Copied settings">
      {sections.map((id) => {
        const title = SECTION_TITLES[id];
        const dirty = changed.includes(id) ? "true" : undefined;
        return open.has(id) ? (
          <li key={id} className="copy-open" data-dirty={dirty}>
            {card(id)}
            <Button size="sm" kind="quiet" className="copy-done" aria-label={`Done with ${title}`} onClick={() => onDone(id)}>Done</Button>
          </li>
        ) : (
          <li key={id} className="copy-line" data-dirty={dirty}>
            <span className="copy-t">{title}</span>
            <span className="copy-v">{values[id]}</span>
            <Button size="sm" kind="quiet" aria-label={`Change ${title}`} onClick={() => onOpen(id)}>Change</Button>
          </li>
        );
      })}
    </ul>
  );
}
