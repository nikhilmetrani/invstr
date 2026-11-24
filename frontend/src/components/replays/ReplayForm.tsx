import { useId, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  getAccounts, getDayStrategies, getReplays, getStrategiesFull, startReplay,
  type DayStrategyRow, type ReplayRow, type ReplayStocks, type StrategyRow,
} from "../../api";
import Icon from "../Icon";
import { BUSY } from "./replayText";

const MAX_DAYS = 60;
const MAX_MONTHS = 36;
const STOCK_CHOICES: { value: ReplayStocks; label: string }[] = [
  { value: "STRATEGY", label: "The strategy's stocks" }, { value: "BROADER", label: "A broader list (S&P 500 + TSX 60)" },
];

type Pick = { id: number; name: string; archived: boolean; day: boolean; useScan: boolean };
const fromInvesting = (r: StrategyRow): Pick => ({ id: r.id, name: r.name, archived: r.archived, day: false, useScan: false });
const fromDay = (r: DayStrategyRow): Pick => ({ id: r.id, name: r.name, archived: r.archived, day: true, useScan: r.definition.use_scan });

/** Start a replay: pick a strategy, then the fields for its kind. `again` prefills from an earlier run. */
export default function ReplayForm({ strategyId, again, onStarted, onCancel }: {
  strategyId: number | null; again: ReplayRow | null; onStarted: (r: ReplayRow) => void; onCancel: () => void;
}) {
  const qc = useQueryClient();
  const [picked, setPicked] = useState<number | null>(strategyId);
  const [days, setDays] = useState(again?.kind === "DAY" ? String(again.days_requested) : "20");
  const [months, setMonths] = useState(again?.kind === "INVESTING" && again.months ? String(again.months) : "6");
  const [cashCad, setCashCad] = useState(again?.kind === "INVESTING" ? String(Number(again.cash_cad)) : "25000");
  const [cashUsd, setCashUsd] = useState(again?.kind === "INVESTING" ? String(Number(again.cash_usd)) : "25000");
  const [from, setFrom] = useState("");
  const [stocksChoice, setStocksChoice] = useState<ReplayStocks | null>(again?.stocks ?? null);
  const stratId = useId();
  const daysId = useId();
  const monthsId = useId();
  const cadId = useId();
  const usdId = useId();
  const fromId = useId();

  const active = useQuery({ queryKey: ["strategies", "active"], queryFn: () => getStrategiesFull(false) });
  const archived = useQuery({ queryKey: ["strategies", "archived"], queryFn: () => getStrategiesFull(true) });
  const dayActive = useQuery({ queryKey: ["strategies", "day", "active"], queryFn: () => getDayStrategies(false) });
  const dayArchived = useQuery({ queryKey: ["strategies", "day", "archived"], queryFn: () => getDayStrategies(true) });
  const every = [active, archived, dayActive, dayArchived];
  const choices: Pick[] = [
    ...(active.data ?? []).map(fromInvesting), ...(dayActive.data ?? []).map(fromDay),
    ...(archived.data ?? []).map(fromInvesting), ...(dayArchived.data ?? []).map(fromDay),
  ];
  const strategy = choices.find((c) => c.id === picked) ?? null;
  const invest = strategy != null && !strategy.day;
  const isDay = strategy != null && strategy.day;
  const stocks: ReplayStocks = stocksChoice ?? (isDay && strategy.useScan ? "BROADER" : "STRATEGY");

  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts, enabled: invest });
  const settingsFrom = (accounts.data ?? []).filter((a) => a.kind === "INVESTING");
  const list = useQuery({ queryKey: ["replays", "all"], queryFn: () => getReplays() });
  const anyBusy = (list.data ?? []).some((r) => BUSY.has(r.status));

  const n = Number(days);
  const daysOk = /^\d+$/.test(days) && n >= 1 && n <= MAX_DAYS;
  const m = Number(months);
  const monthsOk = /^\d+$/.test(months) && m >= 1 && m <= MAX_MONTHS;
  const cashOk = [cashCad, cashUsd].every((c) => c.trim() !== "" && Number(c) >= 0) && Number(cashCad) + Number(cashUsd) > 0;
  const valid = strategy != null && (invest ? monthsOk && cashOk : daysOk);
  const start = useMutation({
    mutationFn: () => startReplay(invest
      ? { strategy_id: picked!, months: m, stocks, cash_cad: Number(cashCad), cash_usd: Number(cashUsd), ...(from ? { account_id: Number(from) } : {}) }
      : { strategy_id: picked!, days: n, stocks }),
    onSuccess: async (r) => { await qc.invalidateQueries({ queryKey: ["replays"] }); onStarted(r); },
  });

  return (
    <div>
      <h3>New replay</h3>
      {every.some((q) => q.isError) && <p className="error" role="alert">Could not load strategies.</p>}
      <label className="fld" htmlFor={stratId}>Strategy
        <select id={stratId} value={picked ?? ""} onChange={(e) => { setPicked(e.target.value ? Number(e.target.value) : null); setStocksChoice(null); }}>
          <option value="">Choose a strategy</option>
          {choices.map((c) => <option key={`${c.day ? "d" : "i"}${c.id}`} value={c.id}>
            {c.name} · {c.day ? "day trading" : "investing"}{c.archived ? " (archived)" : ""}</option>)}
        </select></label>
      {invest && (
        <>
          <label className="fld" htmlFor={monthsId}>Months to replay
            <input id={monthsId} type="number" min="1" max={MAX_MONTHS} value={months} onChange={(e) => setMonths(e.target.value)} /></label>
          <label className="fld" htmlFor={cadId}>Starting cash (CAD)
            <input id={cadId} type="number" min="0" value={cashCad} onChange={(e) => setCashCad(e.target.value)} /></label>
          <label className="fld" htmlFor={usdId}>Starting cash (USD)
            <input id={usdId} type="number" min="0" value={cashUsd} onChange={(e) => setCashUsd(e.target.value)} /></label>
          {settingsFrom.length > 0 && (
            <label className="fld" htmlFor={fromId}>Copy settings from (optional)
              <select id={fromId} value={from} onChange={(e) => setFrom(e.target.value)}>
                <option value="">Default settings</option>
                {settingsFrom.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
              </select></label>
          )}
        </>
      )}
      {isDay && (
        <label className="fld" htmlFor={daysId}>Trading days to replay
          <input id={daysId} type="number" min="1" max={MAX_DAYS} value={days} onChange={(e) => setDays(e.target.value)} /></label>
      )}
      {strategy && (
        <fieldset className="fld">
          <legend>Stocks to replay</legend>
          {STOCK_CHOICES.map((c) => (
            <label key={c.value} className="radio">
              <input type="radio" name="replay-stocks" checked={stocks === c.value} onChange={() => setStocksChoice(c.value)} />{c.label}
            </label>
          ))}
        </fieldset>
      )}
      <p className="note" style={{ minHeight: "2.6em" }}>
        {stocks === "BROADER" && isDay && !strategy.useScan ? "Watching about 560 stocks minute by minute takes much longer."
          : stocks === "BROADER" && invest && monthsOk && m > 3 ? "The broader list is today's index members, so it still favours stocks that survived." : ""}
      </p>
      <p className="note" style={{ minHeight: "2.6em" }}>
        {strategy == null ? "Choose a strategy to replay."
          : invest && !valid ? `Choose 1 to ${MAX_MONTHS} months and some starting cash.`
          : isDay && !daysOk ? `Choose 1 to ${MAX_DAYS} days.`
          : anyBusy ? "A replay is already running; one runs at a time."
          : "A replay gets its prices first, then replays them; prices already stored are reused. Results are estimates, not what live trading would have done."}
      </p>
      {start.isError && <p className="error" role="alert">{start.error.message}</p>}
      <div className="actions">
        <button type="button" className="primary" disabled={!valid || anyBusy || start.isPending} onClick={() => start.mutate()}>
          <Icon name="play" />Start replay</button>
        <button type="button" className="link" onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}
