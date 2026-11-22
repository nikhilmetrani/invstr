import { NavLink, Route, Routes } from "react-router-dom";
import Dashboard from "./pages/Dashboard";

const nav = [
  { to: "/", label: "Dashboard" },
  { to: "/paper", label: "Paper account" },
  { to: "/watchlists", label: "Watchlists" },
  { to: "/settings", label: "Settings" },
];

const Soon = ({ name }: { name: string }) => <p className="muted">{name}: coming soon.</p>;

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
          <Route path="/paper" element={<Soon name="Paper account" />} />
          <Route path="/watchlists" element={<Soon name="Watchlists" />} />
          <Route path="/settings" element={<Soon name="Settings" />} />
        </Routes>
      </main>
    </div>
  );
}
