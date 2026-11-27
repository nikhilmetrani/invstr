import { useNavigate } from "react-router-dom";
import { stockPath } from "../stockPath";
import { upsertSymbol, type SymbolRef } from "../api";
import Drawer from "./Drawer";
import type { TicketSymbol } from "./OrderTicket";
import StockSearch from "./StockSearch";

/** The symbol row for a search result, as the order ticket takes it. */
export async function ticketSymbol(r: SymbolRef): Promise<TicketSymbol> {
  const s = await upsertSymbol(r);
  return { id: s.id, ticker: s.ticker, currency: s.currency, exchange: s.exchange, last_close: null };
}

/** "Buy a stock": search by name or ticker, pick a result, and the caller opens the order ticket for it. */
export default function BuySearch({ onPick, onClose }: { onPick: (symbol: TicketSymbol) => void; onClose: () => void }) {
  const navigate = useNavigate();
  return (
    <Drawer title="Buy a stock" onClose={onClose}>
      <StockSearch label="Search stocks to buy" actionLabel="Buy" width="full" autoFocus clearOnPick={false}
        secondary={{ label: "View", onPick: async (r) => { const s = await upsertSymbol(r); onClose(); navigate(stockPath(s)); } }}
        onPick={async (r) => onPick(await ticketSymbol(r))} />
    </Drawer>
  );
}
