import { useEffect, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, NavLink, useMatch, useNavigate } from "react-router-dom";
import { getAccounts, type AccountSummary } from "../api";
import { marketOpen } from "../market";
import { setLastAccount } from "../account";
import { price } from "../format";
import { NoticeBell, NoticesProvider } from "./Notifications";
import { StatusBlock, StatusPill } from "./Status";

const signed = (v: string) => (Number(v) < 0 ? price(v) : `+${price(v)}`);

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
        {chg !== undefined && <span className={Number(chg) < 0 ? "dn" : "up"}>{signed(chg)}</span>}
      </span>
    </button>
  );
}

function AccountSwitcher({ currentId, allPage }: { currentId: number | null; allPage: boolean }) {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts });
  const all = accounts.data ?? [];
  const current = all.find((a) => a.id === currentId);
  const live = marketOpen(new Date());
  const needle = q.trim().toLowerCase();
  const shown = all.length > 8 && needle ? all.filter((a) => a.name.toLowerCase().includes(needle)) : all;
  const investing = shown.filter((a) => a.kind !== "DAY");
  const day = shown.filter((a) => a.kind === "DAY");
  const close = () => { setOpen(false); setQ(""); };
  const choose = (id: number) => {
    setLastAccount(id);
    close();
    navigate(`/a/${id}`);
  };
  const group = (label: string, rows: AccountSummary[]) => rows.length > 0 && (
    <div role="group" aria-label={label}>
      <div className="menu-label muted small" role="presentation">{label}</div>
      {rows.map((a) => <AccountRow key={a.id} a={a} on={a.id === currentId} live={a.kind === "DAY" && live} onChoose={choose} />)}
    </div>
  );
  return (
    <div className="acctsw" onKeyDown={(e) => { if (e.key === "Escape" && open) { close(); } }}>
      <button type="button" className="acctsw-btn" aria-haspopup="menu" aria-expanded={open}
        aria-label="Switch account" onClick={() => (open ? close() : setOpen(true))}>
        <small>{allPage ? "" : current ? (current.kind === "DAY" ? "Day trading" : "Investing") : "Account"}</small>
        <b>{allPage || !current ? "All accounts" : current.name} ▾</b>
      </button>
      {open && (
        <div className="acctsw-menu" role="menu">
          {all.length > 8 && (
            <input type="search" role="searchbox" className="acctsw-search" aria-label="Search accounts"
              placeholder="Search accounts" value={q} onChange={(e) => setQ(e.target.value)} />
          )}
          <button type="button" role="menuitem" className={allPage ? "on" : undefined}
            onClick={() => { close(); navigate("/all"); }}>
            <span>All accounts</span>
          </button>
          {group("Investing", investing)}
          {group("Day trading", day)}
          <div className="sep" />
          <Link to="/accounts" role="menuitem" onClick={close}>+ New account</Link>
          <Link to="/accounts" role="menuitem" onClick={close}>Manage accounts</Link>
        </div>
      )}
    </div>
  );
}

/** Left sidebar (top bar on phones), main column, optional right-hand `aside` (the ticket column).
 *  Status (gateway, last price update, Run now) is pinned in the sidebar on every page. */
export default function Shell({ children, aside }: { children: ReactNode; aside?: ReactNode }) {
  const home = useMatch("/a/:accountId/*");
  const imp = useMatch("/accounts/:accountId/import");
  const m = home ?? imp;
  const id = m ? Number(m.params.accountId) : null;
  const currentId = id !== null && Number.isInteger(id) ? id : null;
  useEffect(() => { if (currentId !== null) setLastAccount(currentId); }, [currentId]);

  const allPage = useMatch("/all") !== null;
  const homeTo = currentId !== null ? `/a/${currentId}` : "/";
  const activity = currentId !== null ? `/a/${currentId}/activity` : "/";
  const links = [
    { to: homeTo, label: "Home", short: "Home", end: true },
    { to: activity, label: "Activity", short: "Activity", end: true },
    { to: "/watchlists", label: "Watchlists", short: "Lists", end: false },
    { to: "/strategies", label: "Strategies", short: "Strategies", end: false },
    { to: "/replays", label: "Replays", short: "Replays", end: false },
    { to: "/accounts", label: "Accounts", short: "Accounts", end: false },
    // Settings lives in the Accounts page header on phones.
    { to: "/settings", label: "Settings", short: "Settings", end: false, tab: false },
  ];
  return (
    <NoticesProvider>
    <div className={aside ? "shell" : "shell no-aside"}>
      <header className="side">
        <div className="logo">invstr</div>
        <div className="acct-head">
          <AccountSwitcher currentId={currentId} allPage={allPage} />
          <NoticeBell />
        </div>
        <nav className="side-nav" aria-label="Main">
          {links.map((l) => <NavLink key={l.label} to={l.to} end={l.end} className="nv">{l.label}</NavLink>)}
        </nav>
        <div className="side-sp" />
        <div className="side-status"><StatusBlock /></div>
        <div className="top-status"><StatusPill /></div>
      </header>
      <main className="main">{children}</main>
      {aside && <aside className="ticket-col" aria-label="Order ticket">{aside}</aside>}
      <nav className="tabbar" aria-label="Tabs">
        {links.filter((l) => l.tab !== false).map((l) => <NavLink key={l.label} to={l.to} end={l.end}>{l.short}</NavLink>)}
      </nav>
    </div>
    </NoticesProvider>
  );
}
