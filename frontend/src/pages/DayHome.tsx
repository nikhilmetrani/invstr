import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import { getAccounts, getDashboard, getHistory, type DayLive, type HistoryRange } from "../api";
import AccountPanel from "../components/AccountPanel";
import BracketTicket from "../components/BracketTicket";
import DayLog from "../components/DayLog";
import DayPositions from "../components/day/DayPositions";
import DayStrip from "../components/day/DayStrip";
import DayTrades from "../components/day/DayTrades";
import { signed, tone } from "../components/day/dayFormat";
import { useDayLive } from "../components/day/useDayLive";
import Drawer from "../components/Drawer";
import Icon from "../components/Icon";
import PageHeader from "../components/PageHeader";
import ScanStrip from "../components/ScanStrip";
import Shell from "../components/Shell";
import ValueChart from "../components/ValueChart";
import { price } from "../format";

const LOG_KEY = "day.logOpen";
const RANGES: { value: HistoryRange; label: string }[] = [
  { value: "1W", label: "1W" }, { value: "1M", label: "1M" }, { value: "3M", label: "3M" },
  { value: "1Y", label: "1Y" }, { value: "ALL", label: "All" },
];

function readLogOpen(): boolean {
  try { return localStorage.getItem(LOG_KEY) !== "false"; } catch { return true; }
}

function priceLine(d: DayLive, polling: boolean) {
  if (d.as_of_local == null) return "No prices yet today";
  return `Prices as of ${d.as_of_local}${d.delayed ? " (15 min delayed)" : ""}${d.source === "yahoo" ? " from Yahoo (stand-in)" : ""}${polling ? " · updates every minute" : ""}`;
}

/** A day-trading account on `/a/:id`. */
export default function DayHome() {
  const id = Number(useParams().accountId);
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [range, setRange] = useState<HistoryRange>("1W");
  const [buying, setBuying] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [logOpen, setLogOpen] = useState(readLogOpen);
  const toggleLog = () => {
    const next = !logOpen;
    setLogOpen(next);
    try { localStorage.setItem(LOG_KEY, String(next)); } catch { /* storage unavailable */ }
  };

  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts });
  const dash = useQuery({ queryKey: ["dashboard", id], queryFn: () => getDashboard(id) });
  const history = useQuery({ queryKey: ["history", id, range], queryFn: () => getHistory(id, range) });
  const live = useDayLive(id);
  const me = accounts.data?.find((x) => x.id === id);

  if (!Number.isInteger(id)) return <Shell><p className="error" role="alert">Unknown account.</p></Shell>;
  const d = live.data;
  const a = dash.data?.account;
  const since = a ? Number(a.since_start_cad) : 0;
  const pct = a ? Number(a.change_pct) : 0;

  return (
    <Shell>
      <PageHeader title={me?.name ?? "Account"}
        sub={<><span className="tag">DAY</span> <span>{d ? priceLine(d, live.polling) : ""}</span></>}>
        <button type="button" className="primary" onClick={() => setBuying(true)}><Icon name="buy" />Buy</button>
        <button type="button" className="ghost" disabled={!me} onClick={() => setSettingsOpen(true)}><Icon name="settings" />Settings</button>
      </PageHeader>

      {dash.isError && <p className="error" role="alert">Could not load the account: {dash.error.message}</p>}
      {a && (
        <div className="value">
          <div className="big">{price(a.total_cad)}</div>
          <div className="chg">
            {d && <><span className={tone(d.pnl_cad)}>{signed(d.pnl_cad)} today</span>{" · "}</>}
            <span className={since < 0 ? "dn" : "up"}>{since < 0 ? "▼" : "▲"} {price(String(Math.abs(since)))} ({pct < 0 ? "-" : "+"}{Math.abs(pct).toFixed(2)}%)</span>
            {" since start"}
          </div>
        </div>
      )}

      <div className="chart-head">
        <div className="tabs" role="group" aria-label="Chart range">
          {RANGES.map((r) => (
            <button key={r.value} type="button" aria-pressed={r.value === range} className={r.value === range ? "on" : undefined}
              onClick={() => setRange(r.value)}>{r.label}</button>
          ))}
        </div>
      </div>
      {history.data && history.data.length > 1
        ? <ValueChart points={history.data} />
        : <div className="chart-empty">The chart fills in after a few daily price updates.</div>}

      {live.isPending && <p className="muted">Loading…</p>}
      {live.isError && <p className="error" role="alert">Could not load the live page: {live.error.message}</p>}
      {d && (
        <>
          <DayStrip d={d} />
          <div className={logOpen ? "daygrid" : "daygrid logclosed"}>
            <div className="daymain">
              <ScanStrip accountId={id} onSettings={() => setSettingsOpen(true)} />
              <DayPositions rows={d.positions} accountId={id} />
              <DayTrades rows={d.trades} />
            </div>
            <DayLog events={d.events} open={logOpen} onToggle={toggleLog} />
          </div>
        </>
      )}

      {buying && (
        <Drawer title="Buy with a stop and target" onClose={() => setBuying(false)}>
          <BracketTicket accountId={id} onDone={() => {
            setBuying(false);
            void qc.invalidateQueries({ queryKey: ["day-live", id] });
          }} />
        </Drawer>
      )}
      {settingsOpen && (
        <Drawer title={`${me?.name ?? "Account"} settings`} onClose={() => setSettingsOpen(false)}>
          <AccountPanel id={id} name={me?.name ?? "Account"} kind="DAY"
            onDeleted={() => { setSettingsOpen(false); navigate("/"); }} />
        </Drawer>
      )}
    </Shell>
  );
}
