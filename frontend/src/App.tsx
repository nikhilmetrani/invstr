import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Navigate, Route, Routes, useParams } from "react-router-dom";
import { getAccounts } from "./api";
import { getLastAccount } from "./account";
import Shell from "./components/Shell";
import AccountSettings from "./pages/AccountSettings";
import AllAccounts from "./pages/AllAccounts";
import Activity from "./pages/Activity";
import Home from "./pages/Home";
import Import from "./pages/Import";
import NewAccount from "./pages/NewAccount";
import Replays from "./pages/Replays";
import StockPage from "./pages/StockPage";
import Strategies from "./pages/Strategies";
import Settings from "./pages/Settings";
import Watchlists from "./pages/Watchlists";
import WealthsimpleImport from "./pages/WealthsimpleImport";

/** `/` goes to the last used account of either kind, else the first one. */
export function RootRedirect() {
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts });
  if (accounts.isPending) return <Shell><p className="muted">Loading…</p></Shell>;
  if (accounts.isError) return <Shell><p className="error" role="alert">Could not load accounts: {accounts.error.message}</p></Shell>;
  if (accounts.data.length === 0) return <Navigate to="/accounts/new" replace />;
  const last = getLastAccount();
  const target = accounts.data.find((a) => a.id === last) ?? accounts.data[0];
  return <Navigate to={`/a/${target.id}`} replace />;
}

/** Keyed by account so switching accounts resets skipped signals and closes the ticket. */
function HomeRoute() {
  const { accountId } = useParams();
  return <Home key={accountId} />;
}

/** Old day-trading links: `/day/:id` goes to Home, `/day` to the first day account. */
function DayRedirect() {
  const { accountId } = useParams();
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts, enabled: !accountId });
  if (accountId) return <Navigate to={`/a/${accountId}`} replace />;
  if (accounts.isPending) return <Shell><p className="muted">Loading…</p></Shell>;
  if (accounts.isError) return <Shell><p className="error" role="alert">Could not load accounts: {accounts.error.message}</p></Shell>;
  const first = accounts.data.find((a) => a.kind === "DAY");
  if (accounts.data.length === 0) return <Navigate to="/accounts/new" replace />;
  return <Navigate to={first ? `/a/${first.id}` : "/all"} replace />;
}

const page = (el: ReactNode) => <Shell>{el}</Shell>;

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<RootRedirect />} />
      <Route path="/a/:accountId" element={<HomeRoute />} />
      <Route path="/a/:accountId/activity" element={page(<Activity />)} />
      <Route path="/a/:accountId/settings" element={page(<AccountSettings />)} />
      <Route path="/day" element={<DayRedirect />} />
      <Route path="/day/:accountId" element={<DayRedirect />} />
      <Route path="/all" element={page(<AllAccounts />)} />
      <Route path="/accounts" element={<Navigate to="/all" replace />} />
      <Route path="/accounts/new" element={page(<NewAccount />)} />
      <Route path="/accounts/:accountId/import" element={page(<Import />)} />
      <Route path="/import/wealthsimple" element={page(<WealthsimpleImport />)} />
      <Route path="/stocks/:slug" element={<StockPage />} />
      <Route path="/watchlists" element={page(<Watchlists />)} />
      <Route path="/strategies" element={page(<Strategies />)} />
      <Route path="/replays" element={page(<Replays />)} />
      <Route path="/replays/:replayId" element={page(<Replays />)} />
      <Route path="/settings" element={page(<Settings />)} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
