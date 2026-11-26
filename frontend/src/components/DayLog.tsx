import type { ReactNode } from "react";
import type { DayEventRow } from "../api";
import { SectionHead } from "./ui";

const MONEY = /([+\-\u2212]\s?(?:US|C)?\$[\d,]*\.?\d+)/;
const FAILED = /unavailable|did not|didn't|failed|could not|timed out|no answer|error/i;

/** Warnings: data problems and scans that did not work out. */
const isWarning = (e: DayEventRow) => e.kind === "DATA" || (e.kind === "SCAN" && FAILED.test(e.text));

/** The sentence with its signed amounts coloured: a minus is red, a plus is green. */
function sentence(text: string): ReactNode {
  return text.split(MONEY).map((part, i) =>
    i % 2 === 1 ? <span key={i} className={/^[-\u2212]/.test(part) ? "dn" : "up"}>{part}</span> : part);
}

/** "What happened": the plain-words lines of the day, newest first. */
export default function DayLog({ events }: { events: DayEventRow[] }) {
  return (
    <aside className="sec" aria-label="What happened">
      <SectionHead title="What happened" />
      {events.length === 0
        ? <div className="row-meta" style={{ padding: "12px 2px" }}>Nothing yet today.</div>
        : (
          <div className="feed">
            {events.map((e) => (
              <div key={e.id}><time>{e.time}</time><span className={isWarning(e) ? "wn" : undefined}>{sentence(e.text)}</span></div>
            ))}
          </div>
        )}
    </aside>
  );
}
