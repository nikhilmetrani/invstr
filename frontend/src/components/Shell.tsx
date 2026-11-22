import { useEffect, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, NavLink, useMatch, useNavigate } from "react-router-dom";
import { getAccounts, putSettings } from "../api";
import { setLastAccount } from "../account";
import { applyTheme, useTheme, type Theme } from "../theme";
import { price } from "../format";

const THEMES: { value: Theme; label: string }[] = [
  { value: "light", label: "Light" }, { value: "dark", label: "Dark" }, { value: "auto", label: "Auto" },
];

function ThemeControl() {
  const theme = useTheme();
  const pick = (t: Theme) => {
    applyTheme(t);
    putSettings({ theme: t }).catch(() => { /* the choice still applies locally */ });
  };
  return (
    <div className="theme" role="group" aria-label="Theme">
      {THEMES.map((t) => (
        <button key={t.value} type="button" aria-pressed={theme === t.value} onClick={() => pick(t.value)}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

function AccountSwitcher({ currentId }: { currentId: number | null }) {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts });
  const list = accounts.data ?? [];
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
          <div className="sep" />
          <Link to="/accounts" role="menuitem" onClick={() => setOpen(false)}>All accounts</Link>
        </div>
      )}
    </div>
  );
}

/** Left sidebar (top bar on phones), main column, optional right-hand `aside` (the ticket). */
export default function Shell({ children, aside }: { children: ReactNode; aside?: ReactNode }) {
  const m = useMatch("/a/:accountId/*");
  const id = m ? Number(m.params.accountId) : null;
  const currentId = id !== null && Number.isInteger(id) ? id : null;
  useEffect(() => { if (currentId !== null) setLastAccount(currentId); }, [currentId]);

  const home = currentId !== null ? `/a/${currentId}` : "/";
  const activity = currentId !== null ? `/a/${currentId}/activity` : "/";
  const links = [
    { to: home, label: "Home", end: true }, { to: activity, label: "Activity", end: true },
    { to: "/watchlists", label: "Watchlists", end: false }, { to: "/accounts", label: "Accounts", end: false },
    { to: "/settings", label: "Settings", end: false },
  ];
  return (
    <div className={aside ? "shell" : "shell no-aside"}>
      <header className="side">
        <div className="logo">invstr</div>
        <AccountSwitcher currentId={currentId} />
        <nav className="side-nav" aria-label="Main">
          {links.map((l) => <NavLink key={l.label} to={l.to} end={l.end} className="nv">{l.label}</NavLink>)}
        </nav>
        <div className="side-sp" />
        <ThemeControl />
      </header>
      <main className="main">{children}</main>
      {aside && <aside className="ticket-col" aria-label="Order ticket">{aside}</aside>}
      <nav className="tabbar" aria-label="Tabs">
        {links.map((l) => <NavLink key={l.label} to={l.to} end={l.end}>{l.label}</NavLink>)}
      </nav>
    </div>
  );
}
