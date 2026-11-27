import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { upsertSymbol } from "../api";
import { stockPath } from "../stockPath";
import BracketTicket from "./BracketTicket";
import Drawer from "./Drawer";
import { ticketSymbol } from "./BuySearch";
import OrderTicket, { type TicketSymbol } from "./OrderTicket";
import Icon from "./Icon";
import StockSearch from "./StockSearch";

/** The header search, the top bar's main element on every page: Enter opens the stock page, ⌘/Ctrl+Enter or Buy opens the order ticket for the account in view. */
export default function GlobalSearch({ account, seed, autoFocus, onDone }: {
  account: { id: number; kind?: string } | undefined; seed?: { text: string; n: number }; autoFocus?: boolean; onDone?: () => void;
}) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [ticket, setTicket] = useState<TicketSymbol | null>(null);
  const view = async (r: Parameters<typeof upsertSymbol>[0]) => { const s = await upsertSymbol(r); onDone?.(); navigate(stockPath(s)); };
  const buy = async (r: Parameters<typeof upsertSymbol>[0]) => {
    if (!account) throw new Error("Create an account to buy");
    setTicket(await ticketSymbol(r));
  };
  const close = () => {
    setTicket(null); onDone?.();
    if (account) void qc.invalidateQueries({ queryKey: ["dashboard", account.id] });
    for (const k of ["accounts", "status", "stock", "day-live"]) void qc.invalidateQueries({ queryKey: [k] });
  };
  return (
    <div className="gsearch" role="search">
      <span className="gs-icon"><Icon name="search" /></span>
      <StockSearch label="Search stocks" placeholder="Search stocks by name or ticker" actionLabel="View" nameAction="primary" autoFocus={autoFocus} seed={seed}
        secondary={{ label: "Buy", onPick: buy }} onPick={view} width="full" />
      <kbd className="gs-kbd" aria-hidden="true">/</kbd>
      {ticket && account && account.kind !== "DAY" && (
        <OrderTicket key={ticket.id} accountId={account.id} symbol={ticket} side="BUY" onDone={close} onClose={() => setTicket(null)} />
      )}
      {ticket && account && account.kind === "DAY" && (
        <Drawer title="Buy with a stop and target" onClose={() => setTicket(null)}>
          <BracketTicket accountId={account.id} onDone={close}
            initialSymbol={{ id: ticket.id, ticker: ticket.ticker, currency: ticket.currency, exchange: ticket.exchange, con_id: null, name: "" }} />
        </Drawer>
      )}
    </div>
  );
}
