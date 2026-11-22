import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Navigate, Route, Routes } from "react-router-dom";
import { getAccounts } from "./api";
import { getLastAccount } from "./account";
import Shell from "./components/Shell";
import Accounts from "./pages/Accounts";
import Activity from "./pages/Activity";
import Home from "./pages/Home";
import Import from "./pages/Import";
import Settings from "./pages/Settings";
import Watchlists from "./pages/Watchlists";

/** `/` goes to the last used account, else the first one. */
function RootRedirect() {
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts });
  if (accounts.isPending) return <Shell><p className="muted">Loading…</p></Shell>;
  if (accounts.isError) return <Shell><p className="error" role="alert">Could not load accounts: {accounts.error.message}</p></Shell>;
  const list = accounts.data;
  if (list.length === 0) return <Navigate to="/accounts" replace />;
  const last = getLastAccount();
  const target = list.find((a) => a.id === last) ?? list[0];
  return <Navigate to={`/a/${target.id}`} replace />;
}

const page = (el: ReactNode) => <Shell>{el}</Shell>;

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<RootRedirect />} />
      <Route path="/a/:accountId" element={page(<Home />)} />
      <Route path="/a/:accountId/activity" element={page(<Activity />)} />
      <Route path="/accounts" element={page(<Accounts />)} />
      <Route path="/accounts/:accountId/import" element={page(<Import />)} />
      <Route path="/watchlists" element={page(<Watchlists />)} />
      <Route path="/settings" element={page(<Settings />)} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
