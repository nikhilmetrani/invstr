import { useId, useState } from "react";
import { Button } from "../ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  getAccounts, getAccountSettings, getDayStrategies, getReplays, getStrategiesFull, getWatchlists, startReplay,
  type DayStrategyRow, type ReplayRow, type StrategyRow,
} from "../../api";
import Icon from "../Icon";
import StocksSetting, { type StocksValue } from "../StocksSetting";
import { BUSY } from "./replayText";
import SinglePick, { type PickOption } from "../SinglePick";
import { describeStrategy } from "../../strategyText";
import { describeDayStrategy } from "../../dayStrategyText";

const MAX_DAYS = 60;
const MAX_MONTHS = 36;
type Pick = { id: number; name: string; archived: boolean; day: boolean; markets: ("US" | "CA")[]; rules: string };
/** The rules in plain words for the picker's detail line; none if they can't be described. */
const rulesText = (f: () => string): string => { try { return f(); } catch { return ""; } };
const fromInvesting = (r: StrategyRow): Pick => ({ id: r.id, name: r.name, archived: r.archived, day: false, markets: [],
  rules: rulesText(() => describeStrategy(r.definition)) });
const fromDay = (r: DayStrategyRow): Pick => ({ id: r.id, name: r.name, archived: r.archived, day: true, markets: r.definition.markets,
  rules: r.rules_text ?? rulesText(() => describeDayStrategy(r.definition)) });
const kindName = (p: Pick) => (p.day ? "Day trading" : "Investing");
const strategyOption = (p: Pick): PickOption<number> => ({
  value: p.id, label: p.name, detail: p.rules || undefined, tag: kindName(p), group: p.archived ? `Archived · ${kindName(p).toLowerCase()}` : kindName(p),
});

/** The choice a replay starts from without a "Settings from" account: every watchlist with the scan
 * off (investing), or the scan on in the strategy's markets (day). */
const defaultChoice = (p: Pick): StocksValue => p.day
  ? { watchlists_all: true, watchlist_ids: [], scan_on: true, scan_markets: p.markets, scan_top_n: 20, broader: false }
  : { watchlists_all: true, watchlist_ids: [], scan_on: false, scan_markets: ["US", "CA"], scan_top_n: 10, broader: false };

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
  const [edited, setEdited] = useState<StocksValue | null>(again && again.watchlists_all !== undefined ? {
    watchlists_all: again.watchlists_all, watchlist_ids: again.watchlist_ids, scan_on: again.scan_on,
    scan_markets: again.scan_markets, scan_top_n: again.scan_top_n, broader: again.broader,
  } : null);
  const daysId = useId();
  const monthsId = useId();
  const cadId = useId();
  const usdId = useId();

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

  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts, enabled: invest });
  const settingsFrom = (accounts.data ?? []).filter((a) => a.kind === "INVESTING");
  const fromSettings = useQuery({ queryKey: ["account-settings", from], queryFn: () => getAccountSettings(Number(from)), enabled: invest && from !== "" });
  const lists = useQuery({ queryKey: ["watchlists"], queryFn: getWatchlists, enabled: strategy != null });
  const fromChoice: StocksValue | null = fromSettings.data && from !== "" ? {
    watchlists_all: fromSettings.data.watchlists_all, watchlist_ids: fromSettings.data.watchlist_ids, scan_on: fromSettings.data.scan_on,
    scan_markets: fromSettings.data.scan_markets, scan_top_n: fromSettings.data.scan_top_n, broader: false,
  } : null;
  const choice: StocksValue | null = strategy == null ? null : edited ?? fromChoice ?? defaultChoice(strategy);
  // a day replay's scan picks only in the markets its strategy trades
  const scansTraded = choice != null && choice.scan_on && (!isDay || choice.scan_markets.some((x) => strategy.markets.includes(x)));
  const noStocks = choice != null && !choice.watchlists_all && choice.watchlist_ids.length === 0 && !scansTraded && !choice.broader;
  const list = useQuery({ queryKey: ["replays", "all"], queryFn: () => getReplays() });
  const anyBusy = (list.data ?? []).some((r) => BUSY.has(r.status));

  const n = Number(days);
  const daysOk = /^\d+$/.test(days) && n >= 1 && n <= MAX_DAYS;
  const m = Number(months);
  const monthsOk = /^\d+$/.test(months) && m >= 1 && m <= MAX_MONTHS;
  const cashOk = [cashCad, cashUsd].every((c) => c.trim() !== "" && Number(c) >= 0) && Number(cashCad) + Number(cashUsd) > 0;
  const valid = strategy != null && !noStocks && (from === "" || fromChoice != null || edited != null) && (invest ? monthsOk && cashOk : daysOk);
  const start = useMutation({
    mutationFn: () => startReplay({
      strategy_id: picked!, ...choice!, scan_markets: choice!.scan_markets,
      ...(invest ? { months: m, cash_cad: Number(cashCad), cash_usd: Number(cashUsd), ...(from ? { account_id: Number(from) } : {}) } : { days: n }),
    }),
    onSuccess: async (r) => { await qc.invalidateQueries({ queryKey: ["replays"] }); onStarted(r); },
  });

  return (
    <div>
      <h3>New replay</h3>
      {every.some((q) => q.isError) && <p className="error" role="alert">Could not load strategies.</p>}
      <div className="fld"><span>Strategy</span>
        <SinglePick label="Strategy" noun="strategies" placeholder="Choose a strategy" value={picked} options={choices.map(strategyOption)}
          onChange={(v) => { setPicked(v); setEdited(null); }} /></div>
      {invest && (
        <>
          <label className="fld" htmlFor={monthsId}>Months to replay
            <input id={monthsId} type="number" min="1" max={MAX_MONTHS} value={months} onChange={(e) => setMonths(e.target.value)} /></label>
          <label className="fld" htmlFor={cadId}>Starting cash (CAD)
            <input id={cadId} type="number" min="0" value={cashCad} onChange={(e) => setCashCad(e.target.value)} /></label>
          <label className="fld" htmlFor={usdId}>Starting cash (USD)
            <input id={usdId} type="number" min="0" value={cashUsd} onChange={(e) => setCashUsd(e.target.value)} /></label>
          {settingsFrom.length > 0 && (
            <div className="fld"><span>Copy settings from (optional)</span>
              <SinglePick label="Copy settings from (optional)" noun="accounts" value={from}
                options={[{ value: "", label: "Default settings" }, ...settingsFrom.map((a) => ({ value: String(a.id), label: a.name }))]}
                onChange={(v) => { setFrom(v); setEdited(null); }} /></div>
          )}
        </>
      )}
      {isDay && (
        <label className="fld" htmlFor={daysId}>Trading days to replay
          <input id={daysId} type="number" min="1" max={MAX_DAYS} value={days} onChange={(e) => setDays(e.target.value)} /></label>
      )}
      {choice && (
        <StocksSetting kind="replay" showBroader value={choice} onChange={setEdited} lists={lists.data ?? []}
          traded={isDay ? strategy.markets : undefined} />
      )}
      <p className="note" style={{ minHeight: "2.6em" }}>
        {choice == null ? "" : isDay && choice.broader ? "Watching about 580 stocks minute by minute takes much longer."
          : invest && (choice.broader || choice.scan_on) ? "Fetching prices for this many stocks takes longer."
          : ""}
        {invest && choice?.broader && monthsOk && m > 3 ? " The broader list is today's index members, so it still favours stocks that survived." : ""}
      </p>
      <p className="note" style={{ minHeight: "2.6em" }}>
        {strategy == null ? "Choose a strategy to replay."
          : noStocks && choice?.scan_on ? "The strategy doesn't trade in the markets scanned: scan its markets, or tick watchlists or the broader list."
          : noStocks ? "Tick watchlists, the morning scan or the broader list."
          : invest && !valid ? `Choose 1 to ${MAX_MONTHS} months and some starting cash.`
          : isDay && !daysOk ? `Choose 1 to ${MAX_DAYS} days.`
          : anyBusy ? "A replay is already running; one runs at a time."
          : "A replay gets its prices first, then replays them; prices already stored are reused. Results are estimates, not what live trading would have done."}
      </p>
      {start.isError && <p className="error" role="alert">{start.error.message}</p>}
      <div className="actions">
        <Button kind="primary" disabled={!valid || anyBusy || start.isPending} onClick={() => start.mutate()}>
          <Icon name="play" />Start replay</Button>
        <Button kind="quiet" size="sm" onClick={onCancel}>Cancel</Button>
      </div>
    </div>
  );
}
