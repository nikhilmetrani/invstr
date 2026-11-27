import { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useQuery } from "@tanstack/react-query";
import { Link, NavLink, useLocation, useMatch, useNavigate } from "react-router-dom";
import { getAccounts, type AccountSummary } from "../api";
import { marketOpen } from "../market";
import { getLastAccount, setLastAccount } from "../account";
import { price, signedPrice } from "../format";
import Icon, { type IconName } from "./Icon";
import GlobalSearch from "./GlobalSearch";
import MoreSheet from "./MoreSheet";
import { NoticeBell, NoticesProvider } from "./Notifications";
import { StatusBlock, StatusDot, StatusPill } from "./Status";
import SideResizer from "./SideResizer";
import { IconButton, usePopover } from "./ui";
import { SIDE_RAIL, useDesktop, useSidebar } from "./useSidebar";

const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join("");

function AccountRow({ a, on, live, onChoose }: { a: AccountSummary; on: boolean; live: boolean; onChoose: (id: number) => void }) {
  const chg = a.today_change_cad;
  return (
    <button type="button" role="menuitem" className={on ? "on" : undefined} onClick={() => onChoose(a.id)}>
      <span className="sw-name">
        {live && <span className="dot" aria-hidden="true" />}
        {live && <span className="sr-only">live</span>}
        {a.name}
      </span>
      <span className="sw-nums">
        <span className="muted">{price(a.total_cad)}</span>
        {chg !== undefined && <span className={Number(chg) < 0 ? "dn" : Number(chg) > 0 ? "up" : undefined}>{signedPrice(chg)}</span>}
      </span>
    </button>
  );
}

function AccountSwitcher({ current, allPage, all, rail }: { current: AccountSummary | undefined; allPage: boolean; all: AccountSummary[]; rail: boolean }) {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const currentId = current?.id ?? null;
  const live = marketOpen(new Date());
  const needle = q.trim().toLowerCase();
  const shown = all.length > 8 && needle ? all.filter((a) => a.name.toLowerCase().includes(needle)) : all;
  const investing = shown.filter((a) => a.kind !== "DAY");
  const day = shown.filter((a) => a.kind === "DAY");
  const btn = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<CSSProperties>({});
  const close = useCallback((refocus = false) => {
    setOpen(false); setQ("");
    if (refocus) btn.current?.focus();
  }, []);
  usePopover(open, close, [btn, menu]);
  // Fixed to the card, outside the sidebar's clipping: below it, or to its right in the collapsed rail.
  const place = useCallback(() => {
    const el = btn.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const vw = window.innerWidth, vh = window.innerHeight;
    const width = Math.min(Math.max(r.width, 300), Math.max(0, vw - 32));
    const top = rail ? r.top : r.bottom + 4;
    const left = rail ? r.right + 8 : Math.max(8, Math.min(r.left, vw - width - 16));
    setPos({ top, left, width, maxHeight: Math.max(160, vh - top - 16) });
  }, [rail]);
  useLayoutEffect(() => {
    if (!open) return;
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => { window.removeEventListener("resize", place); window.removeEventListener("scroll", place, true); };
  }, [open, place]);
  const choose = (id: number) => {
    setLastAccount(id);
    close(true);
    navigate(`/a/${id}`);
  };
  const group = (label: string, rows: AccountSummary[]) => rows.length > 0 && (
    <div role="group" aria-label={label}>
      <div className="menu-label muted small" role="presentation">{label}</div>
      {rows.map((a) => <AccountRow key={a.id} a={a} on={a.id === currentId} live={a.kind === "DAY" && live} onChoose={choose} />)}
    </div>
  );
  const chg = current?.today_change_cad;
  return (
    <div className="acctsw">
      <button type="button" className="acctsw-btn" ref={btn} aria-haspopup="menu" aria-expanded={open}
        aria-label="Switch account" title={rail ? (allPage ? "All accounts" : current?.name) : undefined} onClick={() => (open ? close() : setOpen(true))}>
        {rail && <span className="acct-ini" aria-hidden="true">{allPage ? "All" : current ? initials(current.name) : "?"}</span>}
        <small>{allPage ? "Overview" : current ? (current.kind === "DAY" ? "Day trading" : "Investing") : "Account"}</small>
        <b>{allPage ? "All accounts" : current ? current.name : "Choose account"}</b>
        <Icon name="chevronDown" />
        {!allPage && current && (
          <span className="acct-n">{price(current.total_cad)}
            {chg !== undefined && <span className={Number(chg) < 0 ? "dn" : Number(chg) > 0 ? "up" : undefined}> {signedPrice(chg)} today</span>}
          </span>
        )}
      </button>
      {open && createPortal(
        <div className="acctsw-menu" role="menu" ref={menu} style={pos}>
          {all.length > 8 && (
            <input type="search" role="searchbox" className="acctsw-search" aria-label="Search accounts"
              placeholder="Search accounts" value={q} onChange={(e) => setQ(e.target.value)} />
          )}
          <button type="button" role="menuitem" className={allPage ? "on" : undefined}
            onClick={() => { close(true); navigate("/all"); }}>
            <span>All accounts</span>
          </button>
          {group("Investing", investing)}
          {group("Day trading", day)}
          <div className="sep" />
          <Link to="/accounts" role="menuitem" onClick={() => close(true)}>+ New account</Link>
          <Link to="/accounts" role="menuitem" onClick={() => close(true)}>Manage accounts</Link>
        </div>,
        document.body,
      )}
    </div>
  );
}

const MORE_PATHS = ["/watchlists", "/accounts", "/settings"];

/** Left sidebar (top bar and tab bar on phones), main column, optional right-hand `aside` (the ticket column).
 *  Status (gateway, last price update, Run now) is pinned in the sidebar on every page. */
export default function Shell({ children, aside }: { children: ReactNode; aside?: ReactNode }) {
  const home = useMatch("/a/:accountId/*");
  const imp = useMatch("/accounts/:accountId/import");
  const m = home ?? imp;
  const id = m ? Number(m.params.accountId) : null;
  const routeId = id !== null && Number.isInteger(id) ? id : null;
  useEffect(() => { if (routeId !== null) setLastAccount(routeId); }, [routeId]);

  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts });
  const all = accounts.data ?? [];
  // The account in view: the route's, else the last one used if it still exists, else the first.
  const last = getLastAccount();
  const currentId = routeId ?? (accounts.data
    ? (all.find((a) => a.id === last) ?? all[0])?.id ?? null
    : null);
  const current = all.find((a) => a.id === currentId);

  const allPage = useMatch("/all") !== null;
  const [more, setMore] = useState(false);
  const { pathname } = useLocation();
  const moreOn = MORE_PATHS.some((p) => pathname === p || pathname.startsWith(`${p}/`)) && !pathname.endsWith("/import");
  const homeTo = currentId !== null ? `/a/${currentId}` : "/";
  const activityTo = currentId !== null ? `/a/${currentId}/activity` : "/";
  const desktop = useDesktop();
  const sb = useSidebar();
  const rail = desktop && sb.collapsed;
  const sideW = rail ? `${SIDE_RAIL}px` : `${sb.width}px`;
  // The notification flyout is portaled to body, so it reads the width from the root element.
  useEffect(() => {
    document.documentElement.style.setProperty("--side-w", sideW);
    return () => { document.documentElement.style.removeProperty("--side-w"); };
  }, [sideW]);
  // Header search: always shown on desktop; on phones a top-bar button opens a row under the bar.
  const [searchOpen, setSearchOpen] = useState(false);
  const [seed, setSeed] = useState<{ text: string; n: number } | undefined>();
  const [focusN, setFocusN] = useState(0);
  const showSearch = desktop || searchOpen;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey || e.defaultPrevented) return;
      if (document.querySelector("[role=dialog][aria-modal=true]")) return;
      const el = e.target as HTMLElement | null;
      if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable)) return;
      e.preventDefault();
      setSearchOpen(true); setFocusN((n) => n + 1);
    };
    const onAsk = (e: Event) => {
      const text = String((e as CustomEvent).detail ?? "");
      setSearchOpen(true); setSeed((s) => ({ text, n: (s?.n ?? 0) + 1 }));
    };
    const onEsc = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setSearchOpen((o) => {
        if (o) setTimeout(() => document.getElementById("search-toggle")?.focus(), 0);
        return false;
      });
    };
    window.addEventListener("keydown", onEsc);
    window.addEventListener("keydown", onKey);
    window.addEventListener("invstr:search", onAsk);
    return () => { window.removeEventListener("keydown", onEsc); window.removeEventListener("keydown", onKey); window.removeEventListener("invstr:search", onAsk); };
  }, []);
  useEffect(() => {
    if (focusN > 0) document.querySelector<HTMLInputElement>(".topbar input[role=\"combobox\"]")?.focus();
  }, [focusN]);
  const side = (to: string, label: string, icon: IconName, end = false) => (
    <NavLink key={label} to={to} end={end} className="nv" title={rail ? label : undefined} aria-label={rail ? label : undefined}>
      <Icon name={icon} /><span className="nv-l">{label}</span>
    </NavLink>
  );
  const tab = (to: string, label: string, icon: IconName, end = false) => (
    <NavLink key={label} to={to} end={end}><Icon name={icon} />{label}</NavLink>
  );
  return (
    <NoticesProvider>
    <div className={["shell", aside ? "" : "no-aside", rail ? "side-collapsed" : ""].filter(Boolean).join(" ")}
      style={{ "--side-w": sideW } as CSSProperties}>
      <header className="side">
        <div className="logo">
          <span>{rail ? "i" : "invstr"}</span>
          <span className="logo-tools">
            <NoticeBell />
            {desktop && <IconButton icon={rail ? "expand" : "collapse"} label={rail ? "Expand sidebar" : "Collapse sidebar"}
              aria-expanded={!rail} onClick={sb.toggle} />}
          </span>
        </div>
        <AccountSwitcher current={current} allPage={allPage} all={all} rail={rail} />
        <nav className="side-nav" aria-label="Main">
          {!allPage && <>
            <div className="nav-grp">This account</div>
            {side(homeTo, "Home", "home", true)}
            {side(activityTo, "Activity", "activity", true)}
          </>}
          <div className="nav-grp">Workspace</div>
          {side("/strategies", "Strategies", "strategy")}
          {side("/watchlists", "Watchlists", "star")}
          {side("/replays", "Replays", "replay")}
          {side("/accounts", "Accounts", "account")}
          {side("/settings", "Settings", "settings")}
        </nav>
        <div className="side-sp" />
        <div className="side-status">{rail ? <StatusDot /> : <StatusBlock />}</div>
        {desktop && !rail && <SideResizer width={sb.width} onWidth={sb.setWidth} onReset={sb.reset} />}
        <div className="top-status"><StatusPill /></div>
        {!desktop && <IconButton icon="search" label="Search stocks" id="search-toggle" aria-controls="top-search" aria-expanded={searchOpen} onClick={() => setSearchOpen((o) => !o)} />}
      </header>
      <main className="main">
        {showSearch && (
          <div className="topbar" id="top-search">
            <GlobalSearch account={current} seed={seed} autoFocus={!desktop} onDone={() => { if (!desktop) setSearchOpen(false); }} />
          </div>
        )}
        {children}
      </main>
      {aside && <aside className="ticket-col" aria-label="Order ticket">{aside}</aside>}
      <nav className="tabbar" aria-label="Tabs">
        {tab(homeTo, "Home", "home", true)}
        {tab(activityTo, "Activity", "activity", true)}
        {tab("/strategies", "Strategies", "strategy")}
        {tab("/replays", "Replays", "replay")}
        <button type="button" className={moreOn || more ? "on" : undefined} aria-haspopup="dialog" onClick={() => setMore(true)}>
          <Icon name="more" />More
        </button>
      </nav>
      {more && <MoreSheet onClose={() => setMore(false)} />}
    </div>
    </NoticesProvider>
  );
}
