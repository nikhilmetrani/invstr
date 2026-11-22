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
  account: Account; gateway: Gateway | null; last_run: LastRun | null; problems: string[];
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
      if (typeof body?.detail === "string") detail = body.detail;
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
