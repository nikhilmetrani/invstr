import Icon from "./Icon";
import type { DayEventRow } from "../api";

/** "What happened": the plain-words lines of the day, newest first. Collapsible on wide screens
 *  (the page owns and remembers the state); a section under the page on narrow ones. */
export default function DayLog({ events, open, onToggle }: {
  events: DayEventRow[]; open: boolean; onToggle: () => void;
}) {
  return (
    <aside className={open ? "daylog" : "daylog closed"} aria-label="What happened">
      <div className="daylog-hd">
        <button type="button" className="ghost daylog-toggle" aria-expanded={open}
          aria-label={open ? "Hide log" : "Show log"} onClick={onToggle}>
          <Icon name="list" />{open ? "What happened" : "Log"}
        </button>
      </div>
      <div className="daylog-body">
        {events.length === 0 && <p className="muted small">Nothing yet today.</p>}
        <ul className="plain feed">
          {events.map((e) => (
            <li key={e.id}><time>{e.time}</time>{e.text}</li>
          ))}
        </ul>
      </div>
    </aside>
  );
}
