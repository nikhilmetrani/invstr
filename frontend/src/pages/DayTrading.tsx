import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, Navigate, useNavigate, useParams } from "react-router-dom";
import { getAccounts, getDayLive, sellNow, type DayLive, type DayPosition, type DayTrade } from "../api";
import BracketTicket from "../components/BracketTicket";
import DayLog from "../components/DayLog";
import Drawer from "../components/Drawer";
import Icon from "../components/Icon";
import PageHeader from "../components/PageHeader";
import { gain, money, pctPoints, price, qty } from "../format";

const LOG_KEY = "day.logOpen";
const POLL_MS = 60_000;

function readLogOpen(): boolean {
  try { return localStorage.getItem(LOG_KEY) !== "false"; } catch { return true; }
}

/** Toronto weekdays 09:30 to 16:30: the live loop's window. */
export function marketOpen(now: Date): boolean {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Toronto", weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(now);
  const get = (t: string) => parts.find((p) => p.type === t)?.value ?? "";
  if (get("weekday") === "Sat" || get("weekday") === "Sun") return false;
  const mins = Number(get("hour")) * 60 + Number(get("minute"));
  return mins >= 9 * 60 + 30 && mins <= 16 * 60 + 30;
}

const REASONS = new Set(["target", "stop", "rule", "close", "manual", "limit"]);
const reasonText = (r: string) => { const t = r.toLowerCase(); return REASONS.has(t) ? t : t || "other"; };

const signed = (v: string | null) => (v == null ? "n/a" : gain(v));
const tone = (v: string | null) => (v == null || Number(v) === 0 ? "" : Number(v) > 0 ? "up" : "dn");

function Meter({ label, used, limit, text }: { label: string; used: number | null; limit: number | null; text: string }) {
  const frac = used != null && limit ? Math.min(1, Math.max(0, used / limit)) : 0;
  return (
    <div className="dstat"><span>{label}</span><b>{text}</b>
      <div className="meter"><i style={{ width: `${Math.round(frac * 100)}%` }} /></div></div>
  );
}

/** A thin bar from the stop (left) to the target (right) with a marker where the price is. */
function StopTarget({ p }: { p: DayPosition }) {
  const stop = p.stop == null ? null : Number(p.stop);
  const target = p.target == null ? null : Number(p.target);
  const last = p.last == null ? null : Number(p.last);
  if (stop == null) return <span className="muted">no stop</span>;
  if (target == null || last == null || target <= stop) {
    return <span className="muted">stop {price(p.stop!)}{target == null ? "" : ` → ${price(p.target!)}`}</span>;
  }
  const at = Math.min(1, Math.max(0, (last - stop) / (target - stop)));
  return (
    <div className="stbar">
      <div className="rng" role="img" aria-label={`Price ${Math.round(at * 100)}% of the way from stop to target`}>
        <i style={{ left: `${Math.round(at * 100)}%` }} /></div>
      <span className="muted small">{price(p.stop!)} → {price(p.target!)}</span>
    </div>
  );
}

function Positions({ rows, accountId }: { rows: DayPosition[]; accountId: number }) {
  const qc = useQueryClient();
  const sell = useMutation({
    mutationFn: (id: number) => sellNow(accountId, id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["day-live", accountId] }),
  });
  return (
    <section>
      <h4>Open positions</h4>
      <p className="error sellerr" role="alert">{sell.isError ? sell.error.message : ""}</p>
      {rows.length === 0 ? <p className="muted">No open positions.</p> : (
        <div className="scroll"><table>
          <thead><tr><th>Stock</th><th>Strategy</th><th>Shares</th><th>Entry</th><th>Now</th><th>Stop → Target</th><th>P&amp;L</th><th><span className="sr-only">Sell</span></th></tr></thead>
          <tbody>{rows.map((p) => (
            <tr key={p.id}>
              <td><b>{p.ticker}</b></td><td>{p.strategy ?? "Manual"}</td><td>{qty(p.shares)}</td>
              <td>{price(p.entry)}</td><td>{p.last ? price(p.last) : "n/a"}</td>
              <td><StopTarget p={p} /></td>
              <td className={tone(p.pnl)}>{signed(p.pnl)}</td>
              <td><button type="button" className="ghost" aria-label={`Sell now ${p.ticker}`}
                disabled={sell.isPending} onClick={() => sell.mutate(p.id)}><Icon name="sell" />Sell now</button></td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
    </section>
  );
}

function Trades({ rows }: { rows: DayTrade[] }) {
  return (
    <section>
      <h4>Today's trades</h4>
      {rows.length === 0 ? <p className="muted">No closed trades yet.</p> : (
        <div className="scroll"><table>
          <thead><tr><th>Time</th><th>Stock</th><th>Buy</th><th>Sell</th><th>Why it closed</th><th>P&amp;L</th></tr></thead>
          <tbody>{rows.map((t) => (
            <tr key={t.id}>
              <td>{t.time ?? ""}</td><td><b>{t.ticker}</b></td>
              <td>{t.buy ? price(t.buy) : "n/a"}</td><td>{price(t.sell)}</td>
              <td><span className="tag">{reasonText(t.reason)}</span></td>
              <td className={tone(t.pnl)}>{signed(t.pnl)}</td>
            </tr>
          ))}</tbody>
        </table></div>
      )}
    </section>
  );
}

function Watching({ scan }: { scan: DayLive["scan"] }) {
  const [all, setAll] = useState(false);
  return (
    <section>
      <h4>Watching today <span className="muted small">({scan.length} stocks from the morning scan)</span></h4>
      {scan.length === 0 ? <p className="muted">No scan yet today.</p> : (
        <>
          <p className="muted">{scan.map((r) => r.ticker).join(" · ")}{" "}
            <button type="button" className="link" aria-expanded={all} onClick={() => setAll(!all)}>
              <Icon name="eye" />{all ? "hide the list" : "see all and why"}</button></p>
          {all && (
            <div className="scroll"><table>
              <thead><tr><th>#</th><th>Market</th><th>Stock</th><th>Gap</th><th>Rel. volume</th><th>Why</th></tr></thead>
              <tbody>{scan.map((r) => (
                <tr key={`${r.market}-${r.rank}`}>
                  <td>{r.rank}</td><td>{r.market}</td><td><b>{r.ticker}</b></td>
                  <td>{r.gap_pct == null ? "n/a" : pctPoints(String(r.gap_pct))}</td>
                  <td>{r.rel_volume == null ? "n/a" : `${r.rel_volume.toFixed(1)}×`}</td>
                  <td className="wrap">{r.reason}</td>
                </tr>
              ))}</tbody>
            </table></div>
          )}
        </>
      )}
    </section>
  );
}

function priceLine(d: DayLive, polling: boolean) {
  if (d.as_of_local == null) return "No prices yet today";
  return `Prices as of ${d.as_of_local}${d.delayed ? " (15 min delayed)" : ""}${d.source === "yahoo" ? " from Yahoo (stand-in)" : ""}${polling ? " · updates every minute" : ""}`;
}

function Strip({ d }: { d: DayLive }) {
  const { daily_loss: loss, trades, open } = d.limits;
  return (
    <div className="dstrip">
      <div className="dstat"><span>Today</span><b className={tone(d.pnl_cad)}>{signed(d.pnl_cad)}</b></div>
      <Meter label="Daily loss limit"
        used={loss.used == null ? null : Number(loss.used)} limit={loss.limit == null ? null : Number(loss.limit)}
        text={loss.used == null || loss.limit == null ? "n/a" : `${money(loss.used, "CAD")} / ${money(loss.limit, "CAD")}`} />
      <Meter label="Trades" used={trades.used} limit={trades.limit} text={`${trades.used} / ${trades.limit}`} />
      <Meter label="Open" used={open.used} limit={open.limit} text={`${open.used} / ${open.limit}`} />
      <div className="dstat"><span>Cash</span>
        <b>{["CAD", "USD"].filter((c) => d.cash[c] != null).map((c) => money(d.cash[c], c as "CAD" | "USD")).join(" · ")}</b></div>
      <div className="dstat"><span>Sell at close</span><b>{d.sell_at_close ? "On" : "Off"}</b></div>
    </div>
  );
}

function Live({ accountId }: { accountId: number }) {
  // A one-minute tick re-checks the clock, so a page opened before 09:30 starts polling by itself.
  const [open, setOpen] = useState(() => marketOpen(new Date()));
  useEffect(() => {
    const t = setInterval(() => setOpen(marketOpen(new Date())), POLL_MS);
    return () => clearInterval(t);
  }, []);
  const live = useQuery({
    queryKey: ["day-live", accountId], queryFn: () => getDayLive(accountId),
    refetchInterval: open ? POLL_MS : false,
  });
  const [logOpen, setLogOpen] = useState(readLogOpen);
  const toggleLog = () => {
    const next = !logOpen;
    setLogOpen(next);
    try { localStorage.setItem(LOG_KEY, String(next)); } catch { /* storage unavailable */ }
  };
  if (live.isPending) return <p className="muted">Loading…</p>;
  if (live.isError) return <p className="error" role="alert">Could not load the live page: {live.error.message}</p>;
  const d = live.data;
  return (
    <div className={logOpen ? "daygrid" : "daygrid logclosed"}>
      <div className="daymain">
        <p className="muted small dline">{priceLine(d, open)}</p>
        <Strip d={d} />
        <Positions rows={d.positions} accountId={accountId} />
        <Trades rows={d.trades} />
        <Watching scan={d.scan} />
      </div>
      <DayLog events={d.events} open={logOpen} onToggle={toggleLog} />
    </div>
  );
}

/** `/day`: goes to the first day-trading account, or says how to make one. */
export function DayRoot() {
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts });
  if (accounts.isPending) return <p className="muted">Loading…</p>;
  if (accounts.isError) return <p className="error" role="alert">Could not load accounts: {accounts.error.message}</p>;
  const first = accounts.data.find((a) => a.kind === "DAY");
  if (first) return <Navigate to={`/day/${first.id}`} replace />;
  return (
    <div>
      <PageHeader title="Day trading" />
      <p>You have no day-trading account yet. A day-trading account trades during the session with
        its own limits, and keeps apart from your investing accounts.</p>
      <p><Link className="ghost" to="/accounts"><Icon name="chevron" />Go to Accounts to create one</Link></p>
    </div>
  );
}

export default function DayTrading() {
  const id = Number(useParams().accountId);
  const navigate = useNavigate();
  const [buying, setBuying] = useState(false);
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts });
  const qc = useQueryClient();
  const days = (accounts.data ?? []).filter((a) => a.kind === "DAY");
  return (
    <div>
      <PageHeader title="Day trading">
        {days.length > 1 && (
          <select aria-label="Day-trading account" value={id} onChange={(e) => navigate(`/day/${e.target.value}`)}>
            {days.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
        )}
        {days.length === 1 && <span className="muted">{days[0].name}</span>}
        <button type="button" className="primary" onClick={() => setBuying(true)}><Icon name="buy" />Buy</button>
      </PageHeader>
      <Live accountId={id} />
      {buying && (
        <Drawer title="Buy with a stop and target" onClose={() => setBuying(false)}>
          <BracketTicket accountId={id} onDone={() => {
            setBuying(false);
            void qc.invalidateQueries({ queryKey: ["day-live", id] });
          }} />
        </Drawer>
      )}
    </div>
  );
}
