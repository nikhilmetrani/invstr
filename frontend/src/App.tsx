import { NavLink, Route, Routes } from "react-router-dom";
import Account from "./pages/Account";
import Dashboard from "./pages/Dashboard";
import Settings from "./pages/Settings";
import Watchlists from "./pages/Watchlists";

const nav = [
  { to: "/", label: "Dashboard" },
  { to: "/paper", label: "Paper account" },
  { to: "/watchlists", label: "Watchlists" },
  { to: "/settings", label: "Settings" },
];

export default function App() {
  return (
    <div className="app">
      <header>
        <strong className="brand">invstr</strong>
        <nav>
          {nav.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.to === "/"}>{n.label}</NavLink>
          ))}
        </nav>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/paper" element={<Account />} />
          <Route path="/watchlists" element={<Watchlists />} />
          <Route path="/settings" element={<Settings />} />
        </Routes>
      </main>
    </div>
  );
}
