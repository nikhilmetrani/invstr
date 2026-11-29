// Types mirror backend/invstr/api. Money values and share counts are decimal strings
// (shares have up to 4 decimal places, e.g. "10.5000"; format with `qty`).
export type Currency = "CAD" | "USD";

/** `created_by` is "claude" when Claude made it (`reason` says why), else null. */
export interface Attribution { created_by?: string | null; reason?: string | null }
export type AccountKind = "INVESTING" | "DAY";
export interface AccountSummary {
  id: number; name: string; platform: string; total_cad: string; change_pct: string | null;
  kind?: AccountKind;
  /** Today's change in CAD (decimal string). */
  today_change_cad?: string;
}
/** One row of /api/accounts/summary; the last row is the total (account_id null). */
export interface AccountSetup {
  strategy_count: number; watchlists_all: boolean; watchlist_count: number; watchlist_ids: number[]; scan_on: boolean;
  scan_markets: string[]; scan_top_n: number; auto_trade: boolean;
  day: { max_open_positions: number; max_trades_per_day: number } | null;
}
export interface SummaryRow extends Attribution {
  kind?: AccountKind | null; account_id: number | null; name: string; platform: string; total_cad: string; change_pct: string | null;
  /** What the account is set to do; null on the total row. */
  setup?: AccountSetup | null;
}
export interface Gateway {
  connected: boolean; checked_at: string; last_connected_at: string | null;
  relogin_due_at: string; relogin_warning: boolean;
}
export interface LastRun {
  id: number; market_date: string; started_at: string; finished_at: string | null;
  status: "OK" | "PARTIAL" | "FAILED" | string;
  sources: { symbol: string; source: string }[];
  late: boolean; missing_symbols: string[]; message: string;
}
export interface Sizing {
  shares: string; stop_price: string; max_loss_cad: string; cap_cad: string;
  by_risk: string; by_cap: string; limited_by: string; cost_cad: string;
}
export interface SignalRow {
  id: number; run_date: string; strategy_id: number; strategy_name: string;
  symbol_id: number; ticker: string; currency: Currency; exchange: string;
  /** What indicator_value is, e.g. "RSI", "SMA 50", "Close". */
  indicator_label: string; side: OrderSide;
  close: string; indicator_value: number | null; rank_score: number | null;
  late: boolean; status: string; position_id: number | null;
  fundable: boolean; cost_cad: string | null; sizing: Sizing | null;
  suggested_shares: string | null; max_shares: string | null;
  /** Null for SELL and COVER rows. */
  stop_price: string | null;
  /** Run days between run_date and the latest run's market date; null before any run. */
  run_days_ago: number | null;
  unfundable_reason: "no room under risk limits" | "not enough cash" | null;
  /** SELL and COVER rows only. */
  shares?: string; unrealized_pnl?: string;
}
export interface Trade {
  id: number; position_id: number; side: "BUY" | "SELL"; shares: string; price: string;
  currency: Currency; fill_date: string; reason: string; commission: string;
  realized_pnl: string | null; fx_rate: string; ticker: string;
  /** Who opened the position the trade belongs to, and why (`reason` is SIGNAL / MANUAL / STOP). */
  created_by?: string | null; created_reason?: string | null;
}
/** What the daily run checks for a holding's sell (backend `sell_checks`). */
export type SellCheck =
  | { kind: "rule"; strategy: string; conditions: { text: string; value: string; triggered: boolean }[] }
  | { kind: "no_data" | "none" | "pending" };
export interface PositionView extends Attribution {
  id: number; source: string; strategy_id: number | null; strategy_name: string | null;
  symbol_id: number; ticker: string; currency: Currency; exchange: string; shares: string; avg_cost: string;
  /** Null for imported holdings without a stop. */
  stop_price: string | null; opened_on: string; last_price: string | null;
  /** Signed: a short's value and P&L are negative while it owes more than it was sold for. */
  market_value: string | null; unrealized_pnl: string | null;
  direction: Direction;
  /** The collateral a short holds, not spendable (0 for a long). */
  collateral: string; borrow_fees_paid: string;
  /** Absent when the position comes from a call that does not compute it. */
  sell_check?: SellCheck[];
}
/** BUY/SELL open and close a long; SHORT/COVER open and close a short. */
export type OrderSide = "BUY" | "SELL" | "SHORT" | "COVER";
export type Direction = "LONG" | "SHORT";
export type OrderType = "MARKET" | "LIMIT";
export type Tif = "DAY" | "GTC";
export type StopMode = "PCT" | "PRICE" | "NONE";
/** Mirrors backend OrderBody. Money-like values are decimal strings. */
export interface OrderRequest {
  side: OrderSide; symbol_id: number; shares: string;
  order_type?: OrderType; limit_price?: string | null; tif?: Tif;
  stop_mode?: StopMode; stop_value?: string | null;
  position_id?: number | null; signal_id?: number | null;
  /** A READY holding-plan step this buy fulfils. */
  plan_step_id?: number | null;
}
export interface OrderView {
  id: number; account_id: number; strategy_id: number | null; symbol_id: number;
  ticker: string | null; currency: Currency | null; side: OrderSide; shares: string;
  order_type: OrderType; limit_price: string | null; tif: Tif; stop_mode: StopMode;
  stop_value: string | null; position_id: number | null; signal_id: number | null;
  fill_on: string; status: string; note: string; created_at: string;
}
export interface PreviewHolding {
  id: number; source: string; strategy_name: string | null; shares: string;
  /** LONG when absent. */
  direction?: Direction;
}
export interface Quote {
  price: string | null; price_kind: "minute" | "close" | null; price_at: string | null;
  prev_close: string | null; change_pct: number | null; currency: Currency; market_open: boolean;
}
export type MarketState = "REGULAR" | "PRE" | "POST" | "CLOSED";
/** Pre-market or after-hours price, its change from the last regular close and when it printed. */
export interface ExtendedQuote { kind: "PRE" | "POST"; price: string; change: string; change_pct: number; at: string }
/** The quote the stock page asks for (`?extended=1`): the base quote plus the session state. */
export interface StockQuote extends Quote {
  extended: ExtendedQuote | null; market_state: MarketState; close_at: string | null;
}
export const getQuote = (symbolId: number) => request<Quote>(`/api/symbols/${symbolId}/quote`);
export const getStockQuote = (symbolId: number) => request<StockQuote>(`/api/symbols/${symbolId}/quote?extended=1`);
export interface OrderPreview {
  price_basis: string;
  /** What `price_basis` came from: today's minute price, the last close or the typed limit. */
  price_source?: { price: string | null; kind: "minute" | "close" | "limit"; at: string | null }; suggested_shares: string | null; max_shares: string | null;
  stop_price: string | null; default_stop_pct: string; est_cost: string; commission: string; currency: Currency;
  convert_cad: string; fx_fee_cad: string;
  /** CAD. For a SELL this is negative (net proceeds). */
  total_cad: string;
  buying_power_after_cad: string; warnings: string[]; holdings: PreviewHolding[];
  /** SHORT only. Proceeds, margin and the day's fee are in the stock's currency. */
  short?: {
    proceeds: string; margin: string; borrow_fee_day: string; loss_if_stopped_cad: string | null;
    /** The loss as a percent of account value, 1 dp. */
    loss_if_stopped_pct: string | null;
    buying_power_after_cad: string; stop_price: string | null; max_shares: string | null;
  };
  /** COVER only; null when no open short was chosen. In the stock's currency. */
  cover?: { cost: string; borrow_fees_paid: string; commission: string; profit: string } | null;
}
export interface AccountDashboard {
  total_cad: string; cad_cash: string; usd_cash: string;
  buying_power: Record<Currency, string>; fx_fees_cad: string;
  change_pct: string; today_change_cad: string;
  /** Profit in CAD excluding deposits and imports. */
  since_start_cad: string;
  usd_cad: string | null; stale_fx: boolean; auto_trade: boolean;
  /** Longs' value, the shorts' buy-back value (zero or negative) and the collateral they hold, CAD. */
  long_cad: string; short_cad: string; collateral_cad: string;
}
export interface Dashboard {
  account: AccountDashboard; gateway: Gateway | null; ibkr_enabled: boolean;
  last_run: LastRun | null;
  buy_signals: SignalRow[]; sell_signals: SignalRow[];
  positions: PositionView[]; pending_orders: OrderView[]; recent_closed: Trade[];
  plan_attention: PlanAttention[]; plan_symbol_ids: number[];
}

// --- holding plans ---
export type StepStatus = "WAITING" | "READY" | "ORDERED" | "DONE" | "SKIPPED";
export type PlanTrigger =
  | { kind: "PRICE"; op: "above" | "below"; value: string }
  | { kind: "RULES"; conditions: Condition[] }
  | { kind: "DATE"; on: string }
  | { kind: "EVENT"; text: string };
export interface PlanExit { id: number; text: string; hit_on: string | null }
export interface PlanStep {
  id: number; amount_kind: "SHARES" | "CAD"; amount: string; trigger: PlanTrigger;
  status: StepStatus; ready_on: string | null; order_id: number | null;
}
export interface PlanReview { id: number; on: string; note: string; done_on: string | null; outcome: string }
export interface PlanEvent { id: number; date: string; kind: string; text: string }
export type PlanAttention =
  | { kind: "EXIT"; plan_id: number; symbol_id: number; ticker: string; exit_id: number; text: string; hit_on: string }
  | { kind: "STEP"; plan_id: number; symbol_id: number; ticker: string; step_id: number; position: number;
      amount_kind: "SHARES" | "CAD"; amount: string; ready_on: string | null }
  | { kind: "REVIEW"; plan_id: number; symbol_id: number; ticker: string; review_id: number; on: string; note: string };
export interface HoldingPlan {
  id: number; account_id: number; symbol_id: number; ticker: string; name: string; currency: Currency;
  max_value_cad: string | null; max_loss_cad: string | null; exit_price: string | null; created_at: string;
  shares: string | null; avg_cost: string | null; value_cad: string | null; room_cad: string | null;
  loss_cad: string | null; suggested_exit: string | null;
  exits: PlanExit[]; steps: PlanStep[]; reviews: PlanReview[]; events: PlanEvent[]; attention: PlanAttention[];
}
/** The PUT body: whole lists; items with an id are kept, the rest are new. */
export interface PlanBody {
  max_value_cad: string | null; max_loss_cad: string | null; exit_price: string | null;
  exits: { id?: number; text: string }[];
  steps: { id?: number; amount_kind: "SHARES" | "CAD"; amount: string; trigger: PlanTrigger }[];
  reviews: { id?: number; on: string; note: string }[];
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    let detail = res.statusText || `HTTP ${res.status}`;
    try {
      const body = await res.json();
      const d = body?.detail;
      if (typeof d === "string") detail = d;
      else if (Array.isArray(d))
        detail = d.map((e: { loc?: unknown[]; msg?: string }) => {
          const field = (e.loc ?? []).filter((x) => x !== "body").join(".");
          return field ? `${field}: ${e.msg}` : String(e.msg);
        }).join("; ");
    } catch { /* non-JSON error body */ }
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

const post = (url: string, body?: unknown) =>
  request<unknown>(url, {
    method: "POST",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

const json = (method: string, body: unknown): RequestInit => ({
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});
const acct = (a: number) => `/api/accounts/${a}`;

// --- accounts ---
export type HistoryRange = "1W" | "1M" | "3M" | "1Y" | "ALL";
export interface HistoryPoint { date: string; total_cad: string }
export interface LedgerRow {
  type: "cash" | "trade" | "flow"; id: number; date: string; currency?: Currency;
  amount_cad?: string; // flow rows: IMPORT / REIMPORT of holdings
  amount?: string; kind?: string; note?: string; trade_id?: number | null;
  side?: OrderSide; shares?: string; price?: string; reason?: string; ticker?: string;
  /** Cash rows: the position an entry belongs to (BORROW_FEE), with its stock in `ticker`. */
  position_id?: number | null;
  created_by?: string | null; created_reason?: string | null;
  commission?: string; realized_pnl?: string | null;
  // trade rows: the stock, the owning strategy (null for manual or imported) and a sell's P&L in %
  symbol_id?: number; strategy_id?: number | null; strategy_name?: string | null;
  value?: string; pnl_pct?: string | null;
}
/** Activity totals over `since`..today (all time when `since` is null). */
export interface ActivitySummary {
  since: string | null; net_deposits_cad: string | null;
  realized_pnl: Record<Currency, string>; fees: Record<Currency, string>; buys: number; sells: number;
}
export interface Balances { CAD: string; USD: string }
export interface ConvertBody { from_ccy: Currency; to_ccy: Currency; amount: string; amount_is: "from" | "to" }
export type FxFeeKind = "PCT" | "FIXED";
/** The stocks an account can buy: ticked watchlists (all of them when `watchlists_all`) plus,
 * with the scan on, the top `scan_top_n` morning scan picks a day per market. */
export interface StockSetting {
  watchlists_all: boolean; watchlist_ids: number[]; scan_on: boolean; scan_markets: ("US" | "CA")[]; scan_top_n: number;
}
export interface AccountSettings extends StockSetting {
  name: string; platform: string; risk_pct: string; concentration_pct: string; stop_pct: string;
  commission_per_trade: string; fx_fee_kind: FxFeeKind; fx_fee_value: string; strategy_ids: number[];
  auto_trade: boolean;
  short_enabled: boolean; short_margin_pct: string; borrow_fee_pct: string; short_stop_pct: string;
  /** Null: no cap on shorts. */
  max_short_pct: string | null;
}
export type AccountSettingsBody = Partial<Omit<AccountSettings, "strategy_ids">> & { strategy_ids?: number[] };
export interface DaySettings {
  max_daily_loss_kind: "CAD" | "PCT"; max_daily_loss_value: string; also_sell_on_loss_limit: boolean;
  max_trades_per_day: number; max_open_positions: number; max_position_pct: string; no_buys_after: string;
  slippage_pct: string; sell_at_close: boolean; sell_at_close_from?: string | null;
}
export type DaySettingsBody = Partial<Omit<DaySettings, "sell_at_close_from">>;
export interface NewAccountBody {
  name: string; platform?: string; starting_cash_cad?: string;
  kind?: AccountKind; starting_cash_usd?: string; day_settings?: DaySettingsBody;
}

export const getAccounts = () => request<AccountSummary[]>("/api/accounts");
export const getSummary = () => request<SummaryRow[]>("/api/accounts/summary");
export const createAccount = (body: NewAccountBody) =>
  request<AccountSummary>("/api/accounts", json("POST", body));
export const deleteAccount = (a: number) => request<void>(acct(a), { method: "DELETE" });
export const getAccountSettings = (a: number) => request<AccountSettings>(`${acct(a)}/settings`);
export const getDaySettings = (a: number) => request<DaySettings>(`${acct(a)}/day-settings`);
/** What a new account of this kind starts with (settings without name/platform; day limits for DAY). */
export interface AccountDefaults { settings: Omit<AccountSettings, "name" | "platform">; day_settings: DaySettings | null }
export const getAccountDefaults = (kind: AccountKind) =>
  request<AccountDefaults>(`/api/accounts/defaults?kind=${kind}`);
export const patchDaySettings = (a: number, body: DaySettingsBody) =>
  request<DaySettings>(`${acct(a)}/day-settings`, json("PATCH", body));
export const patchAccount = (a: number, body: AccountSettingsBody) =>
  request<AccountSettings>(acct(a), json("PATCH", body));

export const getDashboard = (a: number) => request<Dashboard>(`${acct(a)}/dashboard`);
/** A day account's value each minute of one session (today once a market opened, else the last one), ISO UTC times. */
export interface DayChart {
  day: string; open: string | null; close: string | null; now: string | null;
  points: { t: string; value_cad: string }[];
  marks: (ReplayTrade & { t: string })[];
}
export const getDayChart = (a: number) => request<DayChart>(`/api/day/accounts/${a}/chart`);
export type TradesRange = "TODAY" | "1W" | "1M" | "3M" | "1Y" | "ALL";
/** An account's positions held at some point in the range (sold ones included), shaped like a replay's. */
export interface AccountPositions { kind: "DAY" | "INVESTING"; start: string; end: string; positions: ReplayPosition[] }
export const getAccountPositions = (a: number, range: TradesRange) =>
  request<AccountPositions>(`${acct(a)}/positions?range=${range}`);
export const getHistory = (a: number, range: HistoryRange = "ALL") =>
  request<HistoryPoint[]>(`${acct(a)}/history?range=${range}`);
export interface OverviewTotals { total_cad: string; today_change_cad: string; since_start_cad: string }
export interface OverviewAccount extends OverviewTotals {
  id: number; name: string; platform: string; kind: AccountKind; change_pct: string | null; spark: string[]; plan_items: number;
  investing: { holdings: number; orders: number; auto_trade: boolean } | null;
  day: { open: number; open_limit: number; trades: number; trades_limit: number;
         loss_used: string | null; loss_limit: string | null; loss_hit: boolean } | null;
}
export interface OverviewHolding {
  symbol_id: number; ticker: string; currency: Currency;
  /** One row per stock and direction; a short's value is negative. `day_change_pct` is the stock's. */
  direction: Direction; shares: string; value_cad: string | null;
  pct_of_total: string | null; day_change_pct: string | null; accounts: { id: number; name: string }[];
}
export interface Overview {
  total: OverviewTotals & { change_pct: string | null };
  groups: Record<AccountKind, OverviewTotals & { count: number }>;
  accounts: OverviewAccount[]; holdings: OverviewHolding[];
}
export const getOverview = () => request<Overview>("/api/overview");
export const getOverviewHistory = (range: HistoryRange, kind?: AccountKind) =>
  request<HistoryPoint[]>(`/api/overview/history?range=${range}${kind ? `&kind=${kind}` : ""}`);
export const getLedger = (a: number, limit = 200) =>
  request<LedgerRow[]>(`${acct(a)}/ledger?limit=${limit}`);
export const getActivitySummary = (a: number, since: string | null) =>
  request<ActivitySummary>(`${acct(a)}/activity/summary${since ? `?since=${since}` : ""}`);
export const ledgerCsvUrl = (a: number) => `${acct(a)}/ledger.csv`;
export const deposit = (a: number, amount_cad: string) =>
  request<Balances>(`${acct(a)}/deposit`, json("POST", { amount_cad }));
export const convert = (a: number, body: ConvertBody) =>
  request<Balances>(`${acct(a)}/convert`, json("POST", body));

// --- orders ---
export const previewOrder = (a: number, req: OrderRequest) =>
  request<OrderPreview>(`${acct(a)}/orders/preview`, json("POST", req));
export const placeOrder = (a: number, req: OrderRequest) =>
  request<OrderView>(`${acct(a)}/orders`, json("POST", req));
export const cancelOrder = (a: number, id: number) =>
  request<void>(`${acct(a)}/orders/${id}`, { method: "DELETE" });
export const skipSignal = (a: number, id: number) =>
  request<{ id: number; status: string; side: string }>(`${acct(a)}/signals/${id}/skip`, { method: "POST" });
/** A null price clears the stop. */
export const setStop = (a: number, positionId: number, price: string | null) =>
  request<PositionView>(`${acct(a)}/positions/${positionId}/stop`, json("PUT", { stop_price: price }));

// --- holdings import ---
export interface ImportRowIn { ticker: string; exchange?: string; currency: string; shares: string; avg_cost: string; symbol_id?: number }
export interface ImportPreviewRow {
  row: { ticker: string; exchange: string; currency: string; shares: string; avg_cost: string };
  symbol_id: number | null; shares: string;
  status: "OK" | "FLOORED" | "UNMATCHED" | "INVALID"; note: string;
}
export interface IbkrPortfolio {
  accounts: string[]; preview: ImportPreviewRow[]; cash: Record<string, string>;
}
export interface ImportCommitBody {
  rows: { symbol_id: number; shares: string; avg_cost: string }[];
  cash?: { CAD?: string; USD?: string }; replace?: boolean;
  /** Links the account to the real one it came from, e.g. "wealthsimple:H123". */
  external_ref?: string;
}
export const importPreview = (a: number, body: { csv: string } | { rows: ImportRowIn[] }) =>
  request<ImportPreviewRow[]>(`${acct(a)}/import/preview`, json("POST", body));
export const importIbkr = (a: number, accountCode?: string) =>
  request<IbkrPortfolio>(`${acct(a)}/import/ibkr`, json("POST",
    accountCode ? { account_code: accountCode } : {}));
export interface WsAccount { key: string; label: string }
export interface WealthsimplePreview {
  accounts: WsAccount[]; account: string | null; ref: string | null; preview: ImportPreviewRow[];
  cash: Record<string, string>; notes: string[];
}
export const importWealthsimple = (a: number, csv: string, account?: string) =>
  request<WealthsimplePreview>(`${acct(a)}/import/wealthsimple`, json("POST",
    account ? { csv, account } : { csv }));
/** A Wealthsimple activities export (vs the app's own template). */
export const isWealthsimpleCsv = (text: string) => {
  const head = text.replace(/^\uFEFF/, "").split(/\r?\n/, 1)[0].toLowerCase();
  return head.includes("activity_type") && head.includes("account_id") && head.includes("net_cash_amount");
};
export interface WsFileAccount {
  key: string; ref: string; label: string; default_name: string;
  linked: { id: number; name: string; empty: boolean } | null;
  preview: ImportPreviewRow[]; cash: Record<string, string>; notes: string[];
}
export interface WsBulkItem {
  ref: string; account_id?: number | null; name?: string | null; replace?: boolean;
  rows: { symbol_id: number; shares: string; avg_cost: string }[]; cash: { CAD: string; USD: string };
}
export const previewWealthsimpleFile = (csv: string) =>
  request<{ accounts: WsFileAccount[] }>("/api/import/wealthsimple/preview", json("POST", { csv }));
export const importWealthsimpleFile = (items: WsBulkItem[]) =>
  request<{ imported: { ref: string; account_id: number; name: string }[] }>(
    "/api/import/wealthsimple", json("POST", { items }));
export const importCommit = (a: number, body: ImportCommitBody) =>
  request<AccountSettings>(`${acct(a)}/import`, json("POST", body));

// --- symbols, watchlists, settings, runs ---
export interface SymbolRef { ticker: string; currency: Currency; exchange: string; con_id: number | null }
export interface SymbolView { id: number; ticker: string; currency: Currency; exchange: string; con_id: number | null; name: string; slug?: string }
export interface Watchlist { id: number; name: string; items: SymbolView[] }
export interface WatchlistStock {
  symbol_id: number; ticker: string; exchange: string; currency: Currency;
  price: string | null; change_pct: number | null; buy_signals: number; held_in: string[];
}
export interface WatchlistStocks { id: number; name: string; used_by: string[]; stocks: WatchlistStock[] }
export interface ImportResult { added: number; skipped: { row: number; reason: string }[] }
export type ThemeSetting = "auto" | "light" | "dark";
export interface AppSettings { relogin_weekday: number; starting_cash_cad: string; theme: ThemeSetting }
export interface RunRow {
  id: number; market_date: string; started_at: string; finished_at: string | null;
  status: string; sources: { symbol: string; source: string }[] | Record<string, unknown>;
  late: boolean; missing_symbols: string[]; message: string;
}

export const searchSymbols = (q: string) =>
  request<SymbolRef[]>(`/api/symbols/search?q=${encodeURIComponent(q)}`);

export const getWatchlists = () => request<Watchlist[]>("/api/watchlists");
export const getWatchlistStocks = (id: number) => request<WatchlistStocks>(`/api/watchlists/${id}/stocks`);
export const createWatchlist = (name: string) => request<Watchlist>("/api/watchlists", {
  method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }),
});
export const deleteWatchlist = (id: number) => request<void>(`/api/watchlists/${id}`, { method: "DELETE" });
export const addWatchlistItem = (id: number, ref: SymbolRef) =>
  request<Watchlist>(`/api/watchlists/${id}/items`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ticker: ref.ticker, currency: ref.currency, exchange: ref.exchange,
      ...(ref.con_id != null ? { con_id: ref.con_id } : {}) }),
  });
export const removeWatchlistItem = (id: number, symbolId: number) =>
  request<Watchlist>(`/api/watchlists/${id}/items/${symbolId}`, { method: "DELETE" });
export const importCsv = (id: number, csv: string) =>
  request<ImportResult>(`/api/watchlists/${id}/import`, {
    method: "POST", headers: { "Content-Type": "text/csv" }, body: csv,
  });

export const getSettings = () => request<AppSettings>("/api/settings");
export const putSettings = (body: Partial<Record<keyof AppSettings, string | number>>) =>
  request<AppSettings>("/api/settings", json("PUT", body));
export interface AppStatus {
  ibkr_enabled: boolean; gateway: Gateway | null; last_run: LastRun | null; running: boolean;
  notifications: Notice[]; dismissed: Notice[];
}
export type NoticeAction = { kind: "run"; label: string } | { kind: "scan"; label: string } | { kind: "link"; label: string; to: string };
export interface Notice {
  key: string; tone: "bad" | "warn" | "info"; title: string; detail: string; tickers: string[]; actions: NoticeAction[];
  /** When it happened (ISO UTC), or null; `day` (YYYY-MM-DD) when only the day is known. */
  at?: string | null; day?: string | null;
}
export type NoticeLists = Pick<AppStatus, "notifications" | "dismissed">;
export const getStatus = () => request<AppStatus>("/api/status");
export const dismissNotices = (keys: string[]) =>
  request<NoticeLists>("/api/notifications/dismiss", json("POST", { keys }));
export const restoreNotices = (keys: string[]) =>
  request<NoticeLists>("/api/notifications/restore", json("POST", { keys }));
export const getRuns = () => request<RunRow[]>("/api/runs?limit=30");
export const startRun = () => post("/api/runs");
export const upsertSymbol = (ref: SymbolRef) =>
  request<SymbolView>("/api/symbols", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ticker: ref.ticker, currency: ref.currency, exchange: ref.exchange,
      ...(ref.con_id != null ? { con_id: ref.con_id } : {}) }),
  });

// --- strategies ---
export type Indicator = "rsi" | "sma" | "ema" | "close" | "open" | "high" | "low" | "volume" | "avg_volume"
  | "lowest_low" | "highest_high" | "days_since_low" | "volatility";
export type CondOp = "above" | "below" | "crosses_above" | "crosses_below";
export interface Operand {
  kind: "indicator" | "number"; indicator?: Indicator; params: { period?: number }; value?: number;
}
export interface Condition { left: Operand; op: CondOp; right: Operand }
/** `direction` is absent on older strategies (LONG); it locks with the rules. */
export interface StrategyDef { buy_all: Condition[]; sell_any: Condition[]; stop_pct: number; direction?: Direction }
/** Decimal strings, null when there is nothing to average. */
export interface TradeStats {
  closed: number; win_rate: string | null; avg_gain_pct: string | null; avg_loss_pct: string | null;
  realized_cad: string | null;
}
/** An account a strategy runs on, with the stocks it can buy: watchlist stocks and the scan. */
export interface StrategyAccount { id: number; name: string; stocks: number; scan_on: boolean; scan_top_n: number }
export interface StrategyRow extends Attribution {
  id: number; name: string; kind?: StrategyKind; definition: StrategyDef;
  active: boolean; archived: boolean; locked: boolean; accounts: StrategyAccount[];
  stats: TradeStats; open_value_cad: string | null;
}
export interface StrategyBody { name: string; definition: StrategyDef }
export type StrategyKind = "INVESTING" | "DAY";
export interface CompareRow {
  /** Day accounts only: buys per trading day. */
  trades_per_day?: string | null;
  account_id: number; name: string; strategies: string[]; auto_trade: boolean;
  series: { date: string; return_pct: string }[]; return_pct: string | null;
  max_drawdown_pct: string | null; stats: TradeStats; invested_pct: string | null;
}
const strat = (id: number) => `/api/strategies/${id}`;
export const getStrategiesFull = (archived = false) =>
  request<StrategyRow[]>(`/api/strategies?archived=${archived}`);
/** Active strategies of both kinds. */
export const getAllStrategies = () => request<StrategyRow[]>("/api/strategies?kind=all");
export const getDayStrategies = (archived = false) =>
  request<DayStrategyRow[]>(`/api/strategies?archived=${archived}&kind=DAY`);
export const createDayStrategy = (body: { name: string; definition: DayStrategyDef }) =>
  request<DayStrategyRow>("/api/strategies", json("POST", { ...body, kind: "DAY" }));
export const updateDayStrategy = (id: number,
  body: { name?: string; definition?: DayStrategyDef; active?: boolean }) =>
  request<DayStrategyRow>(strat(id), json("PUT", body));
export const createStrategy = (body: StrategyBody) =>
  request<StrategyRow>("/api/strategies", json("POST", body));
export const updateStrategy = (id: number, body: Partial<StrategyBody> & { active?: boolean }) =>
  request<StrategyRow>(strat(id), json("PUT", body));
export const duplicateStrategy = (id: number) => request<StrategyRow>(`${strat(id)}/duplicate`, { method: "POST" });
export const archiveStrategy = (id: number) => request<StrategyRow>(`${strat(id)}/archive`, { method: "POST" });
export const restoreStrategy = (id: number) => request<StrategyRow>(`${strat(id)}/restore`, { method: "POST" });
export const deleteStrategy = (id: number) => request<void>(strat(id), { method: "DELETE" });
export const testStrategy = (id: number, body: { name?: string; starting_cash_cad?: string }) =>
  request<{ account_id: number; name: string; activated?: boolean }>(`${strat(id)}/test`, json("POST", body));
export const getCompare = (includeAll = false) =>
  request<CompareRow[]>(`/api/compare?include_all=${includeAll}`);
export const getDayCompare = (includeAll = false) =>
  request<CompareRow[]>(`/api/compare?include_all=${includeAll}&kind=DAY`);

// --- day strategies and replays (mirror backend day/rules.py) ---
export type DayIndicator = "close" | "open" | "high" | "low" | "volume" | "vwap" | "or_high" | "or_low"
  | "rel_volume" | "gap_pct" | "day_high" | "day_low" | "minutes_since_open"
  | "rsi" | "sma" | "ema" | "avg_volume" | "lowest_low" | "highest_high";
export type DayOp = CondOp | "rising" | "falling";
export interface DayOperand {
  kind: "indicator" | "number"; indicator?: DayIndicator; params: Record<string, number>;
  value?: number; scale?: number; bars_ago?: number;
}
export interface DayCondition { left: DayOperand; op: DayOp; right?: DayOperand | null; bars?: number }
export type StopSpec =
  | { kind: "PCT"; pct: number } | { kind: "LEVEL"; level: "or_low" | "vwap" | "day_low" | "or_high" | "day_high"; buffer_pct?: number }
  | { kind: "PRICE"; price: number };
export type TargetSpec =
  | { kind: "NONE" } | { kind: "PCT"; pct: number } | { kind: "R"; r: number }
  | { kind: "LEVEL"; level: "vwap" | "day_high" | "or_high" | "day_low" | "or_low" } | { kind: "PRICE"; price: number };
export interface DayStrategyDef {
  markets: ("US" | "CA")[]; bar_minutes: 1 | 5;
  entry_from: string; entry_until: string; buy_all: DayCondition[]; sell_any: DayCondition[];
  stop: StopSpec; target: TargetSpec; direction?: Direction;
}
export interface DayStrategyRow extends Omit<StrategyRow, "definition"> {
  kind: "DAY"; definition: DayStrategyDef; rules_text?: string;
}
export type ReplayStatus = "QUEUED" | "RUNNING" | "DONE" | "FAILED" | "STOPPED";
export type ReplayStocks = "STRATEGY" | "BROADER";
export interface ReplayDay { date: string; trades: number; pnl_cad: string }
export interface ReplayMonth { month: string; trades: number; pnl_cad: string }
export interface ReplayPoint { date: string; return_pct: string; value_cad?: string }
export interface ReplaySettings {
  risk_pct: string; concentration_pct: string; stop_pct: string; commission_per_trade: string;
  fx_fee_kind: string; fx_fee_value: string;
}
export interface ReplayRow {
  id: number; kind: "DAY" | "INVESTING"; stocks: ReplayStocks; months: number | null;
  /** The stocks it replays: watchlists (all, or these ids), the morning scan (markets, picks a
   * day per market, rebuilt each day from past prices) and the broader list (S&P 500 + TSX 60). */
  watchlists_all: boolean; watchlist_ids: number[]; scan_on: boolean; scan_markets: ("US" | "CA")[];
  scan_top_n: number; broader: boolean;
  strategy_id: number; strategy: string | null; account_id: number; days_requested: number;
  start: string; end: string; status: ReplayStatus; progress: number; message: string; source_note: string;
  created_by: string | null; reason: string | null; started_at: string | null; finished_at: string | null;
  /** The current step's count (e.g. stock-days fetched) and when the step began (UTC, no zone). */
  step_done: number | null; step_total: number | null; step_started_at: string | null; stop_requested: boolean;
  return_pct: string | null; largest_drop_pct: string | null; win_rate: string | null;
  avg_win_pct: string | null; avg_loss_pct: string | null; closed_trades: number;
  trades_per_day: string | null; days: ReplayDay[];
  /** Up to 60 return % points for a sparkline; [] with fewer than 2 snapshots. */
  spark: string[]; end_value_cad: string | null;
  /** First snapshot's value and the gain with deposits taken out (C$); null before any snapshot. */
  start_value_cad: string | null; gain_cad: string | null; cash_cad: string; cash_usd: string;
  /** Investment replays: the stocks chosen at the start; null for day replays. */
  stock_count: number | null; settings: ReplaySettings | null; strategy_kind: "DAY" | "INVESTING" | null;
  /** Investment replays: the rules it ran with, and whether the strategy's rules differ now (null: day
   * replay or the strategy is gone). */
  rules_changed: boolean | null; rules: Record<string, unknown> | null;
  /** The lines (`series`, buy-and-hold's) come only from getReplay, not
   * list rows; list rows' buy_and_hold is null until the replay finishes. */
  series?: ReplayPoint[]; // detail only, both kinds
  buy_and_hold?: { return_pct: string | null; largest_drop_pct: string | null; gain_cad?: string; end_value_cad?: string; series?: ReplayPoint[] } | null;
  trades_per_month?: string | null; months_rows?: ReplayMonth[];
  /** Returns by currency side (detail only; null while queued or running). */
  sides?: ReplaySides | null;
  /** While it runs: PRICES (getting prices) or REPLAYING; null when not busy or before the first step. */
  phase: "PRICES" | "REPLAYING" | null;
  trade_count: number;
  /** Detail only: the last 3 trades, newest first, and (investing) one entry per fill for the graph marks. */
  recent_trades?: ReplayTrade[];
  trade_marks?: ReplayTrade[];
}
export interface ReplayTrade {
  date: string; side: OrderSide; ticker: string; shares: string; price: string;
  currency: Currency; result_pct: string | null;
}
/** One currency side of a replay, in its own currency (CAD side in C$, USD side in US$). */
export interface ReplaySide {
  /** Any cash entry or trade in this currency. */
  used: boolean; currency: Currency;
  start_value: string; end_value: string; flows: string; gain: string;
  /** Gross money moved into / out of the side after the first day (absent on results stored before they were added). */
  moved_in?: string; moved_out?: string;
  /** Gain over start value plus money moved in; null when that base is 0. */
  pct: string | null;
  series: { date: string; pct: string | null; value: string }[];
  /** Buy-and-hold's stocks of this currency; null for day replays or a side without stocks. */
  buy_and_hold: { gain: string; pct: string | null; series: { date: string; pct: string | null }[] } | null;
}
export interface ReplaySides { CAD: ReplaySide; USD: ReplaySide }
export interface ReplayTrade {
  id: number; date: string; time: string | null; ticker: string; currency: Currency; side: OrderSide;
  shares: string; price: string; reason: string; pnl: string | null;
}
/** One position of a replay: every buy of it with its sells (GET /api/replays/{id}/positions). */
export interface ReplayPosition {
  position_id: number; symbol_id: number; ticker: string; currency: string; open: boolean;
  bought_at: string; bought_date: string; sold_at: string | null; sold_date: string | null;
  /** "YYYY-MM" (investment replays) or "YYYY-MM-DD" (day replays). */
  group: string; held_days: number; held_minutes: number | null;
  shares: string; buy_price: string; sell_price: string | null; cost_cad: string;
  result_cad: string | null; result_pct: string | null;
  /** The last sell's reason (SIGNAL, STOP, RULE, LIMIT, MANUAL, ...), or OPEN. */
  exit: string;
  /** An imported holding: "bought" is its import date at its average cost. */
  imported?: boolean;
  /** LONG when absent. For a short, buy_* is the opening short sale and sell_* the cover. */
  direction?: Direction;
}
export interface ReplayStart {
  strategy_id: number; days?: number; months?: number;
  /** Old form, still accepted: BROADER is the broader list. */
  stocks?: ReplayStocks;
  cash_cad?: number; cash_usd?: number; account_id?: number;
  /** The stock choice; left out, it comes from account_id's choice or the defaults. */
  watchlists_all?: boolean; watchlist_ids?: number[]; scan_on?: boolean; scan_markets?: ("US" | "CA")[];
  scan_top_n?: number; broader?: boolean;
}
export const getReplays = (kind?: "DAY" | "INVESTING") => request<ReplayRow[]>(kind ? `/api/replays?kind=${kind}` : "/api/replays");
export const getReplay = (id: number) => request<ReplayRow>(`/api/replays/${id}`);
export const startReplay = (body: ReplayStart) => request<ReplayRow>("/api/replays", json("POST", body));
export const getReplayDay = (id: number, date: string) => request<ReplayTrade[]>(`/api/replays/${id}/days/${date}`);
export const getReplayMonth = (id: number, month: string) => request<ReplayTrade[]>(`/api/replays/${id}/months/${month}`);
export const getReplayPositions = (id: number) => request<ReplayPosition[]>(`/api/replays/${id}/positions`);
export const stopReplay = (id: number) => request<ReplayRow>(`/api/replays/${id}/stop`, { method: "POST" });
export const deleteReplay = (id: number) => request<void>(`/api/replays/${id}`, { method: "DELETE" });

// --- holding plans ---
const plans = (a: number) => `${acct(a)}/plans`;
export interface PlanTemplate { key: string; name: string; description: string; body: PlanBody }
export const getPlanTemplates = (a: number, symbolId: number) =>
  request<PlanTemplate[]>(`${plans(a)}/templates?symbol_id=${symbolId}`);
export const getPlans = (a: number) => request<HoldingPlan[]>(plans(a));
export const createPlan = (a: number, symbol_id: number) =>
  request<HoldingPlan>(plans(a), json("POST", { symbol_id }));
export const savePlan = (a: number, id: number, body: PlanBody) =>
  request<HoldingPlan>(`${plans(a)}/${id}`, json("PUT", body));
export const deletePlan = (a: number, id: number) => request<void>(`${plans(a)}/${id}`, { method: "DELETE" });
export const hitPlanExit = (a: number, id: number, exitId: number, hit: boolean) =>
  request<HoldingPlan>(`${plans(a)}/${id}/exits/${exitId}/hit`, json("POST", { hit }));
export const tickPlanStep = (a: number, id: number, stepId: number) =>
  request<HoldingPlan>(`${plans(a)}/${id}/steps/${stepId}/event`, { method: "POST" });
export const skipPlanStep = (a: number, id: number, stepId: number) =>
  request<HoldingPlan>(`${plans(a)}/${id}/steps/${stepId}/skip`, { method: "POST" });
export const closePlanReview = (a: number, id: number, reviewId: number, outcome: string) =>
  request<HoldingPlan>(`${plans(a)}/${id}/reviews/${reviewId}/close`, json("POST", { outcome }));

// --- Claude connection ---
export interface PositionsRecord extends TradeStats { open_positions: number; open_pnl_cad: string }
export interface Scorecard {
  since: string | null;
  positions: { claude: PositionsRecord; owner: PositionsRecord };
  strategies: { claude: CompareRow[]; owner: CompareRow[]; mixed: CompareRow[] };
}
export const getScorecard = () => request<Scorecard>("/api/claude/scorecard");
export interface ClaudeAction {
  id: number; created_at: string; tool: string; summary: string; reason: string;
  account_id: number | null; strategy_id: number | null; plan_id: number | null;
}
/** With `accountId`, the actions on that account and those on no account. */
export const getClaudeActions = (limit = 20, accountId?: number) =>
  request<{ total: number; actions: ClaudeAction[] }>(
    `/api/claude/actions?limit=${limit}${accountId ? `&account_id=${accountId}` : ""}`);

// --- day trading ---
export interface DayLimit { used: string | null; limit: string | null }
export interface DayPosition {
  id: number; symbol_id: number; ticker: string; currency: Currency;
  strategy_id: number | null; strategy: string | null; shares: string; entry: string;
  last: string | null; stop: string | null; target: string | null; pnl: string | null; opened_at: string | null;
  /** LONG when absent. */
  direction?: Direction;
}
export interface DayTrade {
  id: number; time: string | null; symbol_id: number; ticker: string; currency: Currency;
  shares: string; buy: string | null; sell: string; reason: string; pnl: string | null;
  /** The closing side: SELL (a long) or COVER (a short; `buy` is then the short's entry, `sell` the cover price). */
  side?: "SELL" | "COVER";
}
export interface DayEventRow {
  id: number; at: string; time: string; kind: string; text: string;
  symbol_id: number | null; strategy_id: number | null;
}
export interface ScanRow {
  market: string; side: "UP" | "DOWN"; rank: number; symbol_id: number; ticker: string;
  gap_pct: number | null; rel_volume: number | null; source: string | null; reason: string;
}
export interface DayLive {
  as_of: string | null; as_of_local: string | null; delayed: boolean; source: string | null;
  pnl_cad: string | null;
  limits: { daily_loss: DayLimit; trades: { used: number; limit: number }; open: { used: number; limit: number } };
  cash: Record<string, string>; sell_at_close: boolean;
  positions: DayPosition[]; trades: DayTrade[]; scan: ScanRow[]; events: DayEventRow[];
}
export type BracketStop =
  | { kind: "PCT"; pct: number } | { kind: "LEVEL"; level: "or_low" | "or_high" | "vwap" | "day_low" | "day_high" }
  | { kind: "PRICE"; price: number };
export type BracketTarget =
  | { kind: "NONE" } | { kind: "PCT"; pct: number } | { kind: "R"; r: number }
  | { kind: "LEVEL"; level: "vwap" | "day_high" | "or_high" | "day_low" | "or_low" } | { kind: "PRICE"; price: number };
/** No `shares` means: size from the account's risk per trade. */
export interface BracketRequest {
  symbol_id: number; shares?: string; order_type: OrderType; limit_price?: string | null;
  stop: BracketStop; target: BracketTarget;
  /** BUY when absent. */
  side?: "BUY" | "SHORT";
}
export interface BracketPreview {
  refused: string | null; shares: string | null; est_cost_cad: string | null;
  /** A short's margin held from cash; null for a buy. */
  est_margin_cad: string | null;
  stop: string | null; target: string | null; risk_cad: string | null; warnings: string[];
}
const day = (a: number) => `/api/day/accounts/${a}`;
/** Today's morning scan picks, all markets, ranked (empty before the scan runs). */
export const getDayScans = () => request<ScanRow[]>("/api/day/scans");
export const getDayLive = (a: number) => request<DayLive>(`${day(a)}/live`);
export const previewBracket = (a: number, req: BracketRequest) =>
  request<BracketPreview>(`${day(a)}/orders/preview`, json("POST", req));
export const placeBracket = (a: number, req: BracketRequest) =>
  request<unknown>(`${day(a)}/orders`, json("POST", req));
export const cancelDayOrder = (a: number, orderId: number) =>
  request<void>(`${day(a)}/orders/${orderId}`, { method: "DELETE" });
export const sellNow = (a: number, positionId: number) =>
  request<unknown>(`${day(a)}/positions/${positionId}/sell`, { method: "POST" });

// --- morning scan ---
export type ScanState = "OFF" | "IDLE" | "CLOSED" | "WAITING" | "LATE" | "RAN" | "FAILED" | "NOT_RUN";
export type ScanToday = "BUY" | "HOLDING" | "NONE" | "PENDING";
export interface ScanPick {
  market: "US" | "CA";
  /** UP: gainers (Rising); DOWN: losers (Falling), scanned for short strategies. UP when absent. */
  side?: "UP" | "DOWN";
  rank: number; symbol_id: number; ticker: string;
  gap_pct: number | null; rel_volume: number | null; today: ScanToday; strategies: string[]; held: boolean;
  name?: string; currency?: "CAD" | "USD"; exchange?: string;
  /** Latest 1-minute close today ("minute"), else the last daily close ("close"). */
  price?: string | null; price_kind?: "minute" | "close" | null; price_at?: string | null;
  /** Previous daily close and the change against it, in percent. */
  prev_close?: string | null; change_pct?: number | null;
}
export interface AccountScan {
  date: string; state: ScanState; scanned_at: string | null; sources: string[]; markets: ("US" | "CA")[];
  top_n: number; retrying: boolean; failed: { market: "US" | "CA"; reason: string; open: boolean; retryable?: boolean; hint?: string | null }[]; pending: ("US" | "CA")[]; late?: ("US" | "CA")[]; picks: ScanPick[]; buy_signals: number; prices_as_of?: string | null;
  /** The sides the picks fall in, Rising first. */
  groups?: { side: "UP" | "DOWN"; label: string; count: number }[];
}
export const getScan = (a: number, date?: string) =>
  request<AccountScan>(`${acct(a)}/scan${date ? `?date=${date}` : ""}`);
export interface ScanHistoryRow {
  date: string; state: ScanState; count: number; sources: string[]; buy_signals: number;
  checked: boolean; failed: { market: "US" | "CA"; reason: string; open: boolean; retryable?: boolean; hint?: string | null }[];
  /** The sides the picks fall in, Rising first (absent on older servers). */
  groups?: { side: "UP" | "DOWN"; label: string; count: number }[];
}
export const getScans = (a: number) => request<ScanHistoryRow[]>(`${acct(a)}/scans`);
/** `busy`: the day-trading loop holds its lock; it scans the missing markets by itself once free. */
export interface RetryScanResult { started?: string[]; busy?: boolean; message?: string }
export const retryScan = () => post("/api/scans/retry") as Promise<RetryScanResult>;

// --- research notes (written by Claude Desktop) ---
export type Stance = "BULLISH" | "NEUTRAL" | "BEARISH";
export interface ResearchNote {
  id: number; symbol_id: number; ticker: string; created_at: string; stance: Stance; summary: string;
  key_dates: { date: string; text: string }[]; risks: string[]; sources: { title: string; url: string }[];
  context: string; created_by: string | null; reason: string | null;
}
export const getLatestResearch = (symbolIds: number[]) =>
  request<Record<string, ResearchNote>>(`/api/research/latest?symbol_ids=${symbolIds.join(",")}`);
export const getSymbolResearch = (symbolId: number) => request<ResearchNote[]>(`/api/symbols/${symbolId}/research`);
export const deleteResearch = (id: number) => request<void>(`/api/research/${id}`, { method: "DELETE" });
export const getResearchRequest = (symbolId: number, accountId: number) =>
  request<{ text: string }>(`/api/research/request?symbol_id=${symbolId}&account_id=${accountId}`);


// --- Stock page ---------------------------------------------------------------------------
export interface StockKeyNumbers {
  open: string | null; prev_close: string | null; day_low: string | null; day_high: string | null;
  low_52w: string | null; high_52w: string | null; pos_52w: number | null;
  volume: number | null; avg_volume_20: number | null; volume_ratio: number | null;
  sma50: string | null; sma200: string | null; rsi14: number | null; volatility20: number | null;
  above_sma50: boolean | null; above_sma200: boolean | null;
}
export type BuyCheck =
  | { strategy_id: number; strategy: string; kind: "rule"; conditions: { text: string; value: string; met: boolean }[]; all_met: boolean }
  | { strategy_id: number; strategy: string; kind: "no_data" }
  | { strategy_id: number; strategy: string; kind: "rules_only"; text: string };
export interface StockStrategy {
  strategy_id: number; strategy: string; assigned: boolean;
  signal: { side: OrderSide; indicator_value: number | string | null; fundable: boolean | null; unfundable_reason: string | null } | null;
  check: BuyCheck;
}
export interface StockPlanSummary {
  id: number; max_value_cad: string | null; room_cad: string | null; exit_price: string | null;
  next_step: { id: number; status: string; amount_kind: string; amount: string; trigger: unknown } | null;
}
export interface StockSummary {
  symbol: { id: number; ticker: string; name: string; exchange: string; currency: Currency; yahoo: string; slug: string };
  quote: StockQuote;
  key_numbers: StockKeyNumbers;
  watchlists: { id: number; name: string; member: boolean }[];
  scan_markets: string[];
  account: { id: number; kind: AccountKind };
  positions: PositionView[];
  held_elsewhere: { account_id: number; account_name: string; shares: string }[];
  plan: StockPlanSummary | null;
  strategies: StockStrategy[];
  hints: { signal: "BUY" | "SELL" | null; held: boolean; stance: Stance | null; earnings_in_days: number | null; news_24h: number | null };
}
export type StockRange = "1D" | "1W" | "1M" | "3M" | "1Y" | "5Y" | "ALL";
export interface StockBar { t: string; open: string; high: string; low: string; close: string; volume: number; session?: "PRE" | "REGULAR" | "POST" }
export interface StockMark { t: string; kind: "up" | "down"; label: string }
export interface StockBars { range: StockRange; bars: StockBar[]; marks: StockMark[]; available: StockRange[] }
export interface StockHistory {
  rows: { at: string; account_id: number; account_name: string; kind: OrderSide | "IMPORT"; shares: string; price: string; amount: string; currency: Currency }[];
  replays: { replay_id: number; name: string; months: number; trades: number; return_pct: string | null }[];
}
export type OutsidePartName = "company" | "analysts" | "news" | "related";
/** An outside (Yahoo) part: `loading` (202) is polled, `unavailable` hides the part. */
export type OutsidePart<T> = { status: "loading" } | { status: "unavailable" } | { status: "ok"; fetched_at: string; data: T };
export const getStock = (id: number, accountId: number, all = false) =>
  request<StockSummary>(`/api/stocks/${id}?account_id=${accountId}&all_strategies=${all ? 1 : 0}`);
export interface StockResolved { id: number; ticker: string; currency: Currency; exchange: string; slug: string }
export const resolveStock = (slug: string) => request<StockResolved>(`/api/stocks/resolve/${encodeURIComponent(slug)}`);
export const getStockBars = (id: number, range: StockRange) => request<StockBars>(`/api/stocks/${id}/bars?range=${range}`);
export const getStockHistory = (id: number) => request<StockHistory>(`/api/stocks/${id}/history`);
export const getStockOutside = <T = unknown>(id: number, part: OutsidePartName) =>
  request<OutsidePart<T>>(`/api/stocks/${id}/outside?part=${part}`);
