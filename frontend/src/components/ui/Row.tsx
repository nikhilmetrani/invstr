import { Fragment, type ReactNode } from "react";

export function Row({ title, meta, lines, num, sub, actions, lead, mid, compact, selected, id, onOpen, openLabel, titleAction }: {
  title: ReactNode; meta?: ReactNode[]; /** Extra meta lines under the first. */ lines?: ReactNode[]; num?: ReactNode; sub?: ReactNode; actions?: ReactNode; lead?: ReactNode; /** Between the title and the number (a spark). */ mid?: ReactNode; compact?: boolean;
  selected?: boolean; id?: string; onOpen?: () => void; openLabel?: string;
  /** Shown before the title area, outside the open button (a link must not sit inside a button). */
  titleAction?: ReactNode;
}) {
  const main = (
    <>
      <span className="row-id">
        <span className="row-title">{title}</span>
        {meta && meta.length > 0 && (
          <span className="row-meta">
            {meta.map((m, i) => (
              <Fragment key={i}>{i > 0 && <span className="sep" aria-hidden="true">·</span>}{m}</Fragment>
            ))}
          </span>
        )}
        {lines?.map((l, i) => <span key={i} className="row-meta">{l}</span>)}
      </span>
      {mid}
      {(num !== undefined || sub !== undefined) && (
        <span className="row-num">
          {num !== undefined && <b>{num}</b>}
          {sub !== undefined && <small>{sub}</small>}
        </span>
      )}
    </>
  );
  return (
    <div id={id} className={["row", "row-l", lead && "has-lead", titleAction && "has-tact", compact && "compact", selected && "sel"].filter(Boolean).join(" ")}>
      {lead && <div className="row-lead">{lead}</div>}
      {titleAction && <div className="row-tact">{titleAction}</div>}
      {onOpen
        ? <button type="button" className="row-main" aria-label={openLabel} aria-current={selected ? "true" : undefined} onClick={onOpen}>{main}</button>
        : <div className="row-main">{main}</div>}
      {actions && <div className="row-act">{actions}</div>}
    </div>
  );
}
