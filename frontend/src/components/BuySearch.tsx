import { upsertSymbol, type SymbolRef } from "../api";
import type { TicketSymbol } from "./OrderTicket";

/** The symbol row for a search result, as the order ticket takes it. */
export async function ticketSymbol(r: SymbolRef): Promise<TicketSymbol> {
  const s = await upsertSymbol(r);
  return { id: s.id, ticker: s.ticker, currency: s.currency, exchange: s.exchange, last_close: null };
}
