import type { AccountSetup } from "./api";

/** What an account is set to do, as short phrases for a row's meta line. `watchlistNames` are the
 *  names of the lists it uses (ignored when it uses all of them). Investing and day accounts differ
 *  only in `setup.day`. */
export function setupLine(setup: AccountSetup, watchlistNames: string[]): string[] {
  const n = setup.strategy_count;
  const out = [`${n} ${n === 1 ? "strategy" : "strategies"}`];
  const scan = setup.scan_on ? `scan ${setup.scan_markets.join(", ")} top ${setup.scan_top_n}` : "scan off";
  let lists: string | null = setup.watchlists_all ? "all watchlists" : null;
  if (!lists && setup.watchlist_count > 0) lists = watchlistNames.length ? watchlistNames.join(", ") : `${setup.watchlist_count} ${setup.watchlist_count === 1 ? "watchlist" : "watchlists"}`;
  if (lists && setup.scan_on) out.push(`${lists} + ${scan}`);
  else if (lists) out.push(lists, "scan off");
  else out.push(scan);
  if (setup.day) out.push(`max ${setup.day.max_open_positions} open, ${setup.day.max_trades_per_day} trades a day`);
  else out.push(`auto trading ${setup.auto_trade ? "on" : "off"}`);
  return out;
}
