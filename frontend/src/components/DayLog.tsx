import type { ReactNode } from "react";
import type { DayEventRow } from "../api";
import { SectionHead, Tag } from "./ui";

const MONEY = /([+\-\u2212]\s?(?:US|C)?\$[\d,]*\.?\d+)/;

/** Warnings: data problems (a failed scan arrives as DATA). */
const isWarning = (e: DayEventRow) => e.kind === "DATA";
/** A short opened (SHORT) or closed (COVER): tagged so it stands out from the long buys and sells. */
const isShortFill = (e: DayEventRow) => e.kind === "SHORT" || e.kind === "COVER";

/** The sentence with its signed amounts coloured: a minus is red, a plus is green. */
function sentence(text: string): ReactNode {
  return text.split(MONEY).map((part, i) =>
    i % 2 === 1 ? <span key={i} className={/^[-\u2212]/.test(part) ? "dn" : "up"}>{part}</span> : part);
}

/** "What happened": the plain-words lines of the day, newest first. */
export default function DayLog({ events, bare = false }: { events: DayEventRow[]; bare?: boolean }) {
  return (
    <aside className="sec" aria-label="What happened">
      {!bare && <SectionHead title="What happened" />}
      {events.length === 0
        ? <div className="row-meta day-note">Nothing yet today.</div>
        : (
          <div className="feed">
            {events.map((e) => (
              <div key={e.id}><time>{e.time}</time><span className={isWarning(e) ? "wn" : undefined}>{isShortFill(e) && <><Tag tone="down">Short</Tag> </>}{sentence(e.text)}</span></div>
            ))}
          </div>
        )}
    </aside>
  );
}
