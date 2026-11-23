"""Read-only tools: what Claude can look at. Nothing here writes."""

from __future__ import annotations

import math
from datetime import timedelta

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from sqlalchemy import func, select

from invstr.api.schemas import jsonable, open_position_views, pending_order_views, trade_view
from invstr.data.store import get_frame
from invstr.day.text import describe_day_strategy
from invstr.engine.signals import fundable_flags, visible_signals
from invstr.mcp.common import find_symbol, get_account_row, today, with_session
from invstr.models import (
    Account,
    AccountSnapshot,
    CashEntry,
    HoldingPlan,
    Position,
    Signal,
    SignalAction,
    Strategy,
    Symbol,
    Trade,
)
from invstr.paper.cash import balances
from invstr.paper.plans import attention
from invstr.services.accounts import settings_view, summary_rows
from invstr.services.claude_actions import list_actions
from invstr.services.plans import plan_row
from invstr.services.scorecard import scorecard
from invstr.services.status import status_view
from invstr.services.strategies import compare_rows, strategy_rows
from invstr.strategy.rules import Operand, operand_series
from invstr.strategy.text import describe_strategy

READ_ONLY = ToolAnnotations(readOnlyHint=True)
MAX_DAYS = 3650
MAX_ROWS = 500
MAX_SESSIONS = 400
WARMUP = 200  # sessions before the first returned one, so the longest average is filled in

# What the strategy rules can be built from, at the periods people reach for.
INDICATORS: dict[str, Operand] = {
    f"{name}_{n}" if n else name: Operand(
        kind="indicator", indicator=name, params={"period": n} if n else {})
    for name, n in [("rsi", 14), ("sma", 20), ("sma", 50), ("sma", 200), ("ema", 20),
                    ("volatility", 20), ("avg_volume", 20), ("lowest_low", 20),
                    ("highest_high", 20), ("days_since_low", 20)]
}


def _rules_text(definition: dict) -> str:
    return describe_strategy(definition) if "stop_pct" in definition else describe_day_strategy(definition)


def _clamp(n: int, low: int, high: int) -> int:
    return max(low, min(n, high))


def _num(x) -> float | None:
    return None if x is None or not math.isfinite(x) else round(float(x), 4)


def register_read_tools(server: MCPServer, state) -> None:
    def run(fn):
        return with_session(state, fn)

    @server.tool(annotations=READ_ONLY)
    def list_accounts() -> dict:
        """Every paper account with its value, cash and return since it started (percent)."""
        def go(s):
            d = today(state)
            rows = summary_rows(s, d)[:-1]  # the last row is the total
            out = []
            for r in rows:
                bal = balances(s, as_of=d, account_id=r["account_id"])
                out.append({"id": r["account_id"], "name": r["name"], "platform": r["platform"],
                            "total_cad": r["total_cad"], "change_pct": r["change_pct"],
                            "cad_cash": bal["CAD"], "usd_cash": bal["USD"]})
            return {"accounts": jsonable(out)}
        return run(go)

    @server.tool(annotations=READ_ONLY)
    def get_account(account_id: int) -> dict:
        """One account: its settings (risk %, concentration, stop %, fees, auto trading,
        assigned strategy ids), cash, open holdings (with stop price, owning strategy, who
        opened it and the holding plan, if any) and pending orders."""
        def go(s):
            d = today(state)
            get_account_row(s, account_id)
            plan_ids = dict(s.execute(select(HoldingPlan.symbol_id, HoldingPlan.id).where(
                HoldingPlan.account_id == account_id)).all())
            extra = {p.id: p for p in s.scalars(select(Position).where(
                Position.account_id == account_id, Position.status == "OPEN"))}
            holdings = []
            for h in open_position_views(s, d, account_id=account_id):
                pos = extra[h["id"]]
                holdings.append({**h, "plan_id": plan_ids.get(h["symbol_id"]),
                                 "created_by": pos.created_by, "reason": pos.reason})
            bal = balances(s, as_of=d, account_id=account_id)
            return jsonable({
                "id": account_id, "settings": settings_view(s, account_id),
                "cad_cash": bal["CAD"], "usd_cash": bal["USD"], "holdings": holdings,
                "pending_orders": pending_order_views(s, account_id=account_id)})
        return run(go)

    @server.tool(annotations=READ_ONLY)
    def get_trades(account_id: int, days: int = 90, limit: int = 100, offset: int = 0) -> dict:
        """Trades (fills) of an account, newest first, from the last `days` days (default 90).
        Paged by `limit` (default 100, max 500) and `offset`; `total` counts all in the window.
        Each has its reason (SIGNAL, MANUAL, STOP) and realized P&L on sells."""
        def go(s):
            get_account_row(s, account_id)
            since = today(state) - timedelta(days=_clamp(days, 1, MAX_DAYS))
            where = (Position.account_id == account_id, Trade.fill_date >= since)
            total = s.scalar(select(func.count()).select_from(Trade).join(
                Position, Position.id == Trade.position_id).where(*where))
            rows = s.execute(
                select(Trade, Symbol, Position).join(Position, Position.id == Trade.position_id)
                .join(Symbol, Symbol.id == Position.symbol_id).where(*where)
                .order_by(Trade.fill_date.desc(), Trade.id.desc())
                .limit(_clamp(limit, 1, MAX_ROWS)).offset(max(offset, 0))).all()
            return jsonable({"total": total, "offset": max(offset, 0), "trades": [
                {**trade_view(t, sym, pos), "strategy_id": pos.strategy_id} for t, sym, pos in rows]})
        return run(go)

    @server.tool(annotations=READ_ONLY)
    def get_cash_ledger(account_id: int, days: int = 90, limit: int = 100,
                        offset: int = 0) -> dict:
        """Cash entries of an account (deposits, buys, sells, FX conversions and charges,
        commissions), newest first, from the last `days` days (default 90). Amounts are signed
        in the entry's currency. Paged by `limit` (default 100, max 500) and `offset`; `total`
        counts all in the window."""
        def go(s):
            get_account_row(s, account_id)
            since = today(state) - timedelta(days=_clamp(days, 1, MAX_DAYS))
            where = (CashEntry.account_id == account_id, CashEntry.date >= since)
            total = s.scalar(select(func.count()).select_from(CashEntry).where(*where))
            rows = s.scalars(select(CashEntry).where(*where)
                             .order_by(CashEntry.date.desc(), CashEntry.id.desc())
                             .limit(_clamp(limit, 1, MAX_ROWS)).offset(max(offset, 0)))
            return jsonable({"total": total, "offset": max(offset, 0), "entries": [
                {"id": e.id, "date": e.date, "currency": e.currency, "amount": e.amount,
                 "kind": e.kind, "trade_id": e.trade_id, "note": e.note} for e in rows]})
        return run(go)

    @server.tool(annotations=READ_ONLY)
    def get_value_history(account_id: int, days: int = 90) -> dict:
        """Daily value of an account (CAD) with net deposits, oldest first, last `days` days
        (default 90, max 3650)."""
        def go(s):
            get_account_row(s, account_id)
            since = today(state) - timedelta(days=_clamp(days, 1, MAX_DAYS))
            rows = s.scalars(select(AccountSnapshot).where(
                AccountSnapshot.account_id == account_id, AccountSnapshot.date >= since)
                .order_by(AccountSnapshot.date))
            return jsonable({"points": [{"date": r.date, "total_cad": r.total_cad,
                                         "net_deposits_cad": r.net_deposits_cad} for r in rows]})
        return run(go)

    @server.tool(annotations=READ_ONLY)
    def list_strategies(include_archived: bool = False) -> dict:
        """Strategies with their rules in plain words and as data, watchlists, active /
        archived / locked (locked = traded, rules can no longer change), trade stats and open
        value."""
        def go(s):
            d = today(state)
            rows = strategy_rows(s, archived=False, today=d)
            if include_archived:
                rows += strategy_rows(s, archived=True, today=d)
            return {"strategies": [{**r, "rules": _rules_text(r["definition"])}
                                   for r in rows]}
        return run(go)

    @server.tool(annotations=READ_ONLY)
    def compare_strategies(include_all: bool = False) -> dict:
        """Compare test accounts (those with auto trading on; every account with
        include_all): return %, largest drop, win rate, average gain / loss, how invested."""
        return run(lambda s: {"accounts": compare_rows(
            s, include_all=include_all, today=today(state))})

    @server.tool(annotations=READ_ONLY)
    def claude_scorecard() -> dict:
        """Claude's own record. `positions`: closed trades, win rate, average gain / loss %,
        realized P&L (CAD) and open P&L (CAD) of the holdings Claude opened, next to the
        owner's manual holdings (no strategy, not imported) since Claude's first order.
        `strategies`: strategy test accounts whose strategies Claude created (`claude`) next to
        the owner's (`owner`), and tests mixing both (`mixed`), with return, largest drop and
        win rate. Use it to say honestly how earlier suggestions did."""
        return run(lambda s: scorecard(s, today(state)))

    @server.tool(annotations=READ_ONLY)
    def claude_actions(limit: int = 50, offset: int = 0) -> dict:
        """What Claude changed through this connection, newest first (time, tool, one-line
        summary, reason). Paged by `limit` (default 50, max 500) and `offset`."""
        return run(lambda s: list_actions(s, limit=limit, offset=offset))

    @server.tool(annotations=READ_ONLY)
    def get_signals(days: int = 5, strategy_id: int | None = None,
                    account_id: int | None = None, limit: int = 100, offset: int = 0) -> dict:
        """Signals of the last `days` days (default 5), newest and strongest first, optionally
        for one strategy. Paged by `limit` (default 100, max 500) and `offset`; `total` counts
        all in the window. For each account (or just `account_id`): ACTED (bought or sold),
        SKIPPED, AVAILABLE (can still be acted on), UNFUNDED (with the reason: NO_CASH,
        NO_ROOM, or none when it cannot be sized) or NOT_AVAILABLE (strategy not assigned,
        already held, ...)."""
        def go(s):
            d = today(state)
            where = [Signal.run_date >= d - timedelta(days=_clamp(days, 0, 400))]
            if strategy_id is not None:
                where.append(Signal.strategy_id == strategy_id)
            total = s.scalar(select(func.count()).select_from(Signal).where(*where))
            sigs = list(s.scalars(
                select(Signal).where(*where)
                .order_by(Signal.run_date.desc(), Signal.rank_score.desc(), Signal.id)
                .limit(_clamp(limit, 1, MAX_ROWS)).offset(max(offset, 0))))
            if account_id is not None:
                get_account_row(s, account_id)
            accounts = list(s.scalars(select(Account).where(
                *([] if account_id is None else [Account.id == account_id])).order_by(Account.id)))
            actions = {(a.signal_id, a.account_id): a.status for a in s.scalars(
                select(SignalAction).where(SignalAction.signal_id.in_([x.id for x in sigs])))}
            open_views = {}
            for acc in accounts:
                vis = visible_signals(s, account_id=acc.id, today=d)
                open_views[acc.id] = {v.signal.id: v for v in fundable_flags(
                    s, vis, d, account_id=acc.id)}
            out = []
            for sig in sigs:
                sym = s.get(Symbol, sig.symbol_id)
                st = s.get(Strategy, sig.strategy_id)
                states = []
                for acc in accounts:
                    view = open_views[acc.id].get(sig.id)
                    if (sig.id, acc.id) in actions:
                        state_, reason = actions[(sig.id, acc.id)], None
                    elif view is None:
                        state_, reason = "NOT_AVAILABLE", None
                    elif view.fundable:
                        state_, reason = "AVAILABLE", None
                    else:
                        state_, reason = "UNFUNDED", view.unfundable_reason
                    entry = {"account_id": acc.id, "account_name": acc.name, "state": state_}
                    if reason:
                        entry["reason"] = reason
                    states.append(entry)
                out.append({
                    "id": sig.id, "run_date": sig.run_date, "strategy_id": sig.strategy_id,
                    "strategy_name": st.name, "symbol_id": sig.symbol_id, "ticker": sym.ticker,
                    "currency": sym.currency, "side": sig.side, "close": sig.close,
                    "indicator_value": sig.indicator_value, "rank_score": sig.rank_score,
                    "status": sig.status, "late": sig.late, "accounts": states})
            return jsonable({"total": total, "offset": max(offset, 0), "signals": out})
        return run(go)

    @server.tool(annotations=READ_ONLY)
    def list_plans(account_id: int) -> dict:
        """Holding plans of an account: caps, exit price, steps and their status, reviews,
        history and what needs attention."""
        def go(s):
            get_account_row(s, account_id)
            d = today(state)
            items = attention(s, account_id, d)
            found = s.scalars(select(HoldingPlan).where(HoldingPlan.account_id == account_id)
                              .order_by(HoldingPlan.id))
            return jsonable({"plans": [plan_row(s, p, d, items) for p in found]})
        return run(go)

    @server.tool(annotations=READ_ONLY)
    def get_stock(ticker_or_symbol_id: int | str, sessions: int = 60) -> dict:
        """Stored daily bars of a stock with the indicator values strategy rules use (RSI 14,
        SMA 20/50/200, EMA 20, volatility, average volume, lowest low, highest high and days
        since low over 20 sessions; adjusted prices). Last `sessions` sessions (default 60,
        max 400), oldest first."""
        def go(s):
            sym = find_symbol(s, ticker_or_symbol_id)
            n = _clamp(sessions, 1, MAX_SESSIONS)
            df = get_frame(s, sym.id, today(state), lookback=n + WARMUP)
            series = {name: operand_series(op, df) for name, op in INDICATORS.items()}
            rows = []
            for i in range(max(len(df) - n, 0), len(df)):
                r = df.iloc[i]
                rows.append({
                    "date": df.index[i].isoformat(), "open": _num(r["open"]),
                    "high": _num(r["high"]), "low": _num(r["low"]), "close": _num(r["close"]),
                    "adj_close": _num(r["adj_close"]), "volume": int(r["volume"]),
                    "indicators": {k: _num(v.iloc[i]) for k, v in series.items()}})
            return {"symbol_id": sym.id, "ticker": sym.ticker, "exchange": sym.exchange,
                    "currency": sym.currency, "name": sym.name, "sessions": rows}
        return run(go)

    @server.tool(annotations=READ_ONLY)
    def get_status() -> dict:
        """The data gateway, the latest daily run (and whether one is running now) and any
        run problems."""
        return run(lambda s: status_view(state, s))
