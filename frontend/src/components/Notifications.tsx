import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation } from "react-router-dom";
import { dismissNotices, restoreNotices, type AppStatus, type Notice, type NoticeLists } from "../api";
import { day, noticeWhen } from "../format";
import Icon from "./Icon";
import { useRetryScan } from "./useRetryScan";
import { useStatus, type RunMutation } from "./useStatus";

interface Open { open: boolean; setOpen: (v: boolean) => void }
const OpenCtx = createContext<Open>({ open: false, setOpen: () => {} });
export const useNoticesOpen = () => useContext(OpenCtx);

/** Shares the flyout's open state between the bell and the sidebar's "N to check" button. */
export function NoticesProvider({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return <OpenCtx.Provider value={{ open, setOpen }}>{children}</OpenCtx.Provider>;
}

const dotTone = (n: Notice) => (n.tone === "info" ? "" : ` ${n.tone}`);

function NoticeRow({ n, status, run, onNavigate, onDismiss, disabled }: {
  n: Notice; status: AppStatus; run: RunMutation; onNavigate: () => void; onDismiss: () => void; disabled: boolean;
}) {
  const [showTickers, setShowTickers] = useState(false);
  const retry = useRetryScan();
  const when = noticeWhen(n);
  return (
    <li className="nitem">
      <span className={`dot${dotTone(n)}`} aria-hidden="true" />
      <div className="nbody">
        <div className="nt">{n.title}</div>
        {when && <div className="nwhen" data-testid="nwhen">{when}</div>}
        {n.detail && <div className="nd">{n.detail}</div>}
        {retry.data?.busy && <div className="nd" role="status">{retry.data.message}</div>}
        {retry.isError && <div className="error small" role="alert">{retry.error.message}</div>}
        {showTickers && <div className="nd">{n.tickers.join(", ")}</div>}
        {(n.actions.length > 0 || n.tickers.length > 2) && (
          <div className="nacts">
            {n.actions.map((a, i) => {
              const cls = i === 0 ? "nbtn pri" : "nbtn";
              return a.kind === "run" ? (
                <button key={a.label} type="button" className={cls} disabled={run.isPending || status.running}
                  onClick={() => run.mutate()}>{status.running ? "Updating…" : a.label}</button>
              ) : a.kind === "scan" ? (
                <button key={a.label} type="button" className={cls} disabled={retry.isPending}
                  onClick={() => retry.mutate()}>{a.label}</button>
              ) : (
                <Link key={a.label} to={a.to} className={cls} onClick={onNavigate}>{a.label}</Link>
              );
            })}
            {n.tickers.length > 2 && (
              <button type="button" className="nbtn" aria-expanded={showTickers}
                onClick={() => setShowTickers(!showTickers)}>Which stocks?</button>
            )}
          </div>
        )}
      </div>
      <button type="button" className="ndis" aria-label={`Dismiss: ${n.title}`} title="Dismiss" disabled={disabled}
        onClick={onDismiss}>×</button>
    </li>
  );
}

/** Dismisses or restores notifications and puts the new lists into the status cache. */
function useNoticeChange() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ keys, restore }: { keys: string[]; restore: boolean }) =>
      restore ? restoreNotices(keys) : dismissNotices(keys),
    onSuccess: (lists: NoticeLists) =>
      qc.setQueryData<AppStatus>(["status"], (old) => (old ? { ...old, ...lists } : old)),
  });
}
type NoticeChange = ReturnType<typeof useNoticeChange>;

/** The notification rows, dismissed footer and empty state; used by the flyout and the phone sheet. */
export function NoticeList({ status, run, onNavigate, dismissAll, heading = true, change: given }: {
  status: AppStatus; run: RunMutation; onNavigate: () => void; dismissAll?: boolean;
  /** Show the "Notifications" title in the Dismiss all row (the flyout has its own header). */
  heading?: boolean;
  /** The caller's dismiss/restore mutation (the flyout keeps "Dismiss all" in its header). */
  change?: NoticeChange;
}) {
  const [showDismissed, setShowDismissed] = useState(false);
  const own = useNoticeChange();
  const change = given ?? own;
  const { notifications, dismissed } = status;
  const dismiss = (keys: string[]) => change.mutate({ keys, restore: false });
  const lr = status.last_run;
  return (
    <div className="nlist">
      {dismissAll && (
        <div className="nhead">
          {heading ? <b>Notifications</b> : <span />}
          {notifications.length > 0 && (
            <button type="button" className="nlink"
              onClick={() => dismiss(notifications.slice(0, 50).map((n) => n.key))}>Dismiss all</button>
          )}
        </div>
      )}
      {notifications.length > 0 ? (
        <ul className="plain">
          {notifications.map((n) => (
            <NoticeRow key={n.key} n={n} status={status} run={run} onNavigate={onNavigate}
              disabled={change.isPending} onDismiss={() => dismiss([n.key])} />
          ))}
        </ul>
      ) : (
        <div className="nempty">
          <span className="nok" aria-hidden="true">✓</span>
          <div>All caught up</div>
          {lr?.status === "OK" && <div className="small muted">Prices updated {day(lr.market_date)}</div>}
        </div>
      )}
      {run.isError && <p className="error small" role="alert">{run.error.message}</p>}
      {change.isError && <p className="error small" role="alert">{change.error.message}</p>}
      {dismissed.length > 0 && (
        <div className="nfoot">
          {dismissed.length} dismissed ·{" "}
          <button type="button" className="nlink" aria-expanded={showDismissed}
            onClick={() => setShowDismissed(!showDismissed)}>{showDismissed ? "hide" : "show"}</button>
        </div>
      )}
      {showDismissed && dismissed.length > 0 && (
        <ul className="plain ndismissed">
          {dismissed.map((n) => (
            <li key={n.key} className="nitem">
              <span className={`dot${dotTone(n)}`} aria-hidden="true" />
              <div className="nbody"><div className="nt">{n.title}</div></div>
              <button type="button" className="nbtn" disabled={change.isPending}
                onClick={() => change.mutate({ keys: [n.key], restore: true })}>Restore</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Bell in the sidebar header (desktop only); opens the notification flyout. */
export function NoticeBell() {
  const { status, run } = useStatus();
  const { open, setOpen } = useNoticesOpen();
  const wrap = useRef<HTMLDivElement>(null);
  const fly = useRef<HTMLDivElement>(null);
  const change = useNoticeChange();
  const { pathname, hash } = useLocation();
  useEffect(() => { setOpen(false); }, [pathname, hash, setOpen]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    const onDown = (e: MouseEvent) => {
      if (!(e.target instanceof Node)) return;
      if (wrap.current?.contains(e.target) || fly.current?.contains(e.target)) return;
      if ((e.target as Element).closest?.("[data-notices-trigger]")) return;
      setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    return () => { document.removeEventListener("keydown", onKey); document.removeEventListener("mousedown", onDown); };
  }, [open, setOpen]);
  const st = status.data;
  if (!st) return null;
  const count = st.notifications.length;
  return (
    <div className="bellwrap" ref={wrap}>
      <button type="button" className={open ? "btn btn-icon bell open" : "btn btn-icon bell"} aria-label="Notifications"
        aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon name="bell" />
        {count > 0 && <span className="badge" data-testid="bell-badge">{count}</span>}
      </button>
      {open && createPortal(
        <div className="fly" role="dialog" aria-label="Notifications" ref={fly}>
          <div className="fh">
            <b>Notifications</b>
            {count > 0 && <span className="muted small">{count}</span>}
            {count > 0 && (
              <button type="button" className="nlink fdis" disabled={change.isPending}
                onClick={() => change.mutate({ keys: st.notifications.slice(0, 50).map((x) => x.key), restore: false })}>
                Dismiss all</button>
            )}
            <button type="button" className="fx" aria-label="Close" onClick={() => setOpen(false)}>×</button>
          </div>
          <NoticeList status={st} run={run} onNavigate={() => setOpen(false)} change={change} />
        </div>,
        document.body,
      )}
    </div>
  );
}
