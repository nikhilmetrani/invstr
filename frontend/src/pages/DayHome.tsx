import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import { getAccounts, getDashboard, getHistory, type DayLive, type HistoryRange } from "../api";
import AccountPanel from "../components/AccountPanel";
import DayLog from "../components/DayLog";
import DayPositions from "../components/day/DayPositions";
import DayStrip from "../components/day/DayStrip";
import AccountTrades from "../components/AccountTrades";
import { tone } from "../components/day/dayFormat";
import { useDayLive } from "../components/day/useDayLive";
import Drawer from "../components/Drawer";
import PageHeader from "../components/PageHeader";
import ScanStrip from "../components/ScanStrip";
import Shell from "../components/Shell";
import ValueChart from "../components/ValueChart";
import { Button, Range, Tag } from "../components/ui";
import { Change, RANGES } from "../components/valueBits";
import DayValueChart from "../components/day/DayValueChart";
import { marketOpen } from "../market";
import { price, signedPrice } from "../format";

function priceLine(d: DayLive, polling: boolean) {
  if (d.as_of_local == null) return "No prices yet today";
  return `Prices as of ${d.as_of_local}${d.delayed ? " (15 min delayed)" : ""}${d.source === "yahoo" ? " from Yahoo (stand-in)" : ""}${polling ? " · updates every minute" : ""}`;
}

/** A day-trading account on `/a/:id`. */
export default function DayHome() {
  const id = Number(useParams().accountId);
  const navigate = useNavigate();
  const [range, setRange] = useState<HistoryRange | "1D">("1D");
  const [settingsOpen, setSettingsOpen] = useState(false);

  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts });
  const dash = useQuery({ queryKey: ["dashboard", id], queryFn: () => getDashboard(id) });
  const history = useQuery({ queryKey: ["history", id, range], queryFn: () => getHistory(id, range as HistoryRange), enabled: range !== "1D" });
  const live = useDayLive(id);
  const me = accounts.data?.find((x) => x.id === id);

  if (!Number.isInteger(id)) return <Shell><p className="error" role="alert">Unknown account.</p></Shell>;
  const d = live.data;
  const a = dash.data?.account;
  const pct = a ? Number(a.change_pct) : 0;

  return (
    <Shell>
      <PageHeader
        title={<>{me?.name ?? "Account"} <Tag tone={marketOpen(new Date()) ? "up" : "neutral"}>{marketOpen(new Date()) ? "Market open" : "Market closed"}</Tag></>}
        sub={d ? priceLine(d, live.polling) : "Day trading"}>
        <Button disabled={!me} onClick={() => setSettingsOpen(true)}>Settings</Button>
      </PageHeader>

      {dash.isError && <p className="error" role="alert">Could not load the account: {dash.error.message}</p>}
      <div className="home">
        <div className="hero-head">
          <div>
            {a && (
              <>
                <div className="hero-value">{price(a.total_cad)}</div>
                <div className="hero-sub">
                  <span><Change cad={a.since_start_cad} suffix={` (${pct < 0 ? "-" : "+"}${Math.abs(pct).toFixed(2)}%) since start`} /></span>
                  {d && d.pnl_cad != null && <span className={tone(d.pnl_cad) || "mute"}>{signedPrice(d.pnl_cad)} today</span>}
                </div>
              </>
            )}
          </div>
          <Range value={range} onChange={setRange} options={[{ value: "1D", label: "1D" }, ...RANGES]} />
        </div>
        {range === "1D" ? <DayValueChart accountId={id} />
          : history.data && history.data.length > 1 ? <ValueChart points={history.data} />
          : <div className="chart-empty">The chart fills in after a few daily price updates.</div>}

        {live.isPending && <p className="muted">Loading…</p>}
        {live.isError && <p className="error" role="alert">Could not load the live page: {live.error.message}</p>}
        {d && (
          <>
            <DayStrip d={d} />
            <ScanStrip accountId={id} onSettings={() => setSettingsOpen(true)} />
            <div className="two day-two">
              <div className="stack">
                <DayPositions rows={d.positions} accountId={id} />
              </div>
              <DayLog events={d.events} />
            </div>
            <AccountTrades accountId={id} kind="DAY" />
          </>
        )}
      </div>

      {settingsOpen && (
        <Drawer title={`${me?.name ?? "Account"} settings`} onClose={() => setSettingsOpen(false)}>
          <AccountPanel id={id} name={me?.name ?? "Account"} kind="DAY"
            onDeleted={() => { setSettingsOpen(false); navigate("/"); }} />
        </Drawer>
      )}
    </Shell>
  );
}
