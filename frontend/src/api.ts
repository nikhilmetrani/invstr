// Types mirror backend/invstr/api. Money values are decimal strings.
export type Currency = "CAD" | "USD";

export interface Account {
  total_cad: string; cad_cash: string; usd_cash: string; change_pct: string;
  open_count: number; usd_cad: string | null; stale_fx: boolean;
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
  shares: number; stop_price: string; max_loss_cad: string; cap_cad: string;
  by_risk: number; by_cap: number; limited_by: string; cost_cad: string;
}
export interface SignalRow {
  id: number; run_date: string; strategy_id: number; strategy_name: string;
  symbol_id: number; ticker: string; currency: Currency; side: "BUY" | "SELL";
  close: string; indicator_value: number | null; rank_score: number | null;
  late: boolean; status: string; position_id: number | null;
  fundable: boolean; cost_cad: string | null; sizing: Sizing | null;
  /** Run days between run_date and the latest run's market date; null before any run. */
  run_days_ago: number | null;
  unfundable_reason: "no room under risk limits" | "not enough cash" | null;
  shares?: number; unrealized_pnl?: string;
}
export interface Trade {
  id: number; position_id: number; side: "BUY" | "SELL"; shares: number; price: string;
  currency: Currency; fill_date: string; reason: string; commission: string;
  realized_pnl: string | null; fx_rate: string; ticker: string;
}
export interface PositionView {
  id: number; strategy_id: number | null; strategy_name: string | null; symbol_id: number;
  ticker: string; currency: Currency; shares: number; avg_cost: string; stop_price: string;
  opened_on: string; last_price: string | null; market_value: string | null;
  unrealized_pnl: string | null;
}
export interface OrderView {
  id: number; strategy_id: number | null; symbol_id: number; ticker: string | null;
  currency: Currency | null; side: "BUY" | "SELL"; position_id: number | null;
  signal_id: number | null; risk_pct: string | null; concentration_pct: string | null;
  fill_on: string; status: string; note: string; created_at: string;
}
export interface Dashboard {
  account: Account; gateway: Gateway | null; ibkr_enabled: boolean; last_run: LastRun | null; problems: string[];
  buy_signals: SignalRow[]; sell_signals: SignalRow[]; auto_closed: Trade[];
  positions: PositionView[]; pending_orders: OrderView[];
}
/** Percent units (0-100), sent as strings to keep decimals exact. */
export interface ActOverrides { risk_pct?: string; concentration_pct?: string }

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

export const getDashboard = () => request<Dashboard>("/api/dashboard");
export const actOnSignal = (id: number, overrides?: ActOverrides) =>
  post(`/api/signals/${id}/act`, overrides && Object.keys(overrides).length ? overrides : undefined);
export const skipSignal = (id: number) => post(`/api/signals/${id}/skip`);
export const cancelOrder = (id: number) => request<void>(`/api/orders/${id}`, { method: "DELETE" });

// --- account ---
export interface AccountDetail {
  cad_cash: string; usd_cash: string; holdings_cad: string; total_cad: string;
  usd_cad: string | null; stale_fx: boolean; fx_charges_total: string;
  positions: { CAD: PositionView[]; USD: PositionView[] };
}
export interface LedgerRow {
  type: "cash" | "trade"; id: number; date: string; currency: Currency;
  amount?: string; kind?: string; note?: string;
  side?: "BUY" | "SELL"; shares?: number; price?: string; reason?: string; ticker?: string;
}
export interface HistoryPoint { date: string; total_cad: string; net_deposits_cad: string }
export interface ConvertBody { from_ccy: Currency; to_ccy: Currency; amount: string; amount_is: "from" | "to" }
export interface SymbolRef { ticker: string; currency: Currency; exchange: string; con_id: number | null }
export interface SymbolView { id: number; ticker: string; currency: Currency; exchange: string; con_id: number | null; name: string }
export interface Watchlist { id: number; name: string; items: SymbolView[] }
export interface ImportResult { added: number; skipped: { row: number; reason: string }[] }
export interface AppSettings {
  risk_pct: string; concentration_pct: string; stop_pct: string; fx_charge_pct: string;
  commission_per_trade: string; starting_cash_cad: string; relogin_weekday: number;
}
export interface RunRow {
  id: number; market_date: string; started_at: string; finished_at: string | null;
  status: string; sources: { symbol: string; source: string }[] | Record<string, unknown>;
  late: boolean; missing_symbols: string[]; message: string;
}

export const getAccount = () => request<AccountDetail>("/api/account");
export const getLedger = () => request<LedgerRow[]>("/api/account/ledger");
export const getHistory = () => request<HistoryPoint[]>("/api/account/history");
export const deposit = (amount_cad: string) => post("/api/account/deposit", { amount_cad });
export const convert = (body: ConvertBody) => post("/api/account/convert", body);
export const searchSymbols = (q: string) =>
  request<SymbolRef[]>(`/api/symbols/search?q=${encodeURIComponent(q)}`);
export const placeOrder = (body: { symbol_id: number; side: "BUY" | "SELL"; position_id?: number }) =>
  post("/api/orders", body);

export const getWatchlists = () => request<Watchlist[]>("/api/watchlists");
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
  request<AppSettings>("/api/settings", {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
export const getRuns = () => request<RunRow[]>("/api/runs?limit=30");
export const startRun = () => post("/api/runs");
export const upsertSymbol = (ref: SymbolRef) =>
  request<SymbolView>("/api/symbols", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ticker: ref.ticker, currency: ref.currency, exchange: ref.exchange,
      ...(ref.con_id != null ? { con_id: ref.con_id } : {}) }),
  });
