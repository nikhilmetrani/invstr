import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";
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
import ScanStrip, { useScanTabInfo } from "../components/ScanStrip";
import HomeTabs, { useHomeTab } from "../components/home/HomeTabs";
import DayNextUp, { dayNextCount } from "../components/home/DayNextUp";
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
  // Pending orders (Next up) come from the dashboard: refreshed every minute while the market is open, like the live feed.
  const dash = useQuery({ queryKey: ["dashboard", id], queryFn: () => getDashboard(id),
    refetchInterval: () => (marketOpen(new Date()) ? 60_000 : false) });
  const history = useQuery({ queryKey: ["history", id, range], queryFn: () => getHistory(id, range as HistoryRange), enabled: range !== "1D" });
  const live = useDayLive(id);
  const me = accounts.data?.find((x) => x.id === id);
  const scanInfo = useScanTabInfo(id);
  const orders = dash.data?.pending_orders ?? [];
  const [tab, setTab] = useHomeTab(id, dayNextCount(live.data, orders), null, live.isSuccess && dash.isSuccess);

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
            <HomeTabs value={tab} onChange={setTab} info={{
              open: { count: d.positions.length },
              next: { count: dayNextCount(d, orders) },
              scan: scanInfo,
            }}>
              {tab === "open" && <div className="sec"><DayPositions bare rows={d.positions} accountId={id} /></div>}
              {tab === "next" && <DayNextUp accountId={id} live={d} orders={orders} />}
              {tab === "activity" && (
                <div className="sec home-activity">
                  <DayLog bare events={d.events} />
                  <div><Link className="small" to={`/a/${id}/activity`}>Full activity</Link></div>
                </div>
              )}
              {tab === "trades" && <AccountTrades accountId={id} kind="DAY" />}
              {tab === "scan" && <ScanStrip accountId={id} onSettings={() => setSettingsOpen(true)} empty />}
            </HomeTabs>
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
