import { useEffect, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, NavLink, useMatch, useNavigate } from "react-router-dom";
import { getAccounts } from "../api";
import { setLastAccount } from "../account";
import { price } from "../format";
import { NoticeBell, NoticesProvider } from "./Notifications";
import { StatusBlock, StatusPill } from "./Status";

function AccountSwitcher({ currentId }: { currentId: number | null }) {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts });
  const all = accounts.data ?? [];
  const list = all.filter((a) => a.kind !== "DAY");
  const dayList = all.filter((a) => a.kind === "DAY");
  const current = list.find((a) => a.id === currentId);
  const choose = (id: number) => {
    setLastAccount(id);
    setOpen(false);
    navigate(`/a/${id}`);
  };
  return (
    <div className="acctsw">
      <button type="button" className="acctsw-btn" aria-haspopup="menu" aria-expanded={open}
        aria-label="Switch account" onClick={() => setOpen(!open)}>
        <small>{current?.platform || "Account"}</small>
        <b>{current ? current.name : "All accounts"} ▾</b>
      </button>
      {open && (
        <div className="acctsw-menu" role="menu">
          {list.map((a) => (
            <button key={a.id} type="button" role="menuitem" className={a.id === currentId ? "on" : undefined}
              onClick={() => choose(a.id)}>
              <span>{a.name}</span><span className="muted">{price(a.total_cad)}</span>
            </button>
          ))}
          {dayList.length > 0 && (
            <>
              <div className="sep" />
              <div className="menu-label muted small" role="presentation">Day trading</div>
              {dayList.map((a) => (
                <Link key={a.id} to={`/day/${a.id}`} role="menuitem" onClick={() => setOpen(false)}>
                  <span>{a.name}</span><span className="muted">{price(a.total_cad)}</span>
                </Link>
              ))}
            </>
          )}
          <div className="sep" />
          <Link to="/accounts" role="menuitem" onClick={() => setOpen(false)}>All accounts</Link>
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

  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts });
  const hasDay = (accounts.data ?? []).some((a) => a.kind === "DAY");
  const homeTo = currentId !== null ? `/a/${currentId}` : "/";
  const activity = currentId !== null ? `/a/${currentId}/activity` : "/";
  const links = [
    { to: homeTo, label: "Home", short: "Home", end: true },
    { to: activity, label: "Activity", short: "Activity", end: true },
    { to: "/watchlists", label: "Watchlists", short: "Lists", end: false },
    { to: "/strategies", label: "Strategies", short: "Strategies", end: false },
    { to: "/replays", label: "Replays", short: "Replays", end: false },
    ...(hasDay ? [{ to: "/day", label: "Day trading", short: "Day", end: false }] : []),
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
          <AccountSwitcher currentId={currentId} />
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
