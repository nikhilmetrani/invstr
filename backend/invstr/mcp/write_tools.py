"""Write tools: what Claude can change, each in two steps.

Called without `token`, a tool runs the change in a session it rolls back and returns a
preview: a one-line `summary` with the numbers, `details`, `warnings` and a `token`. Called
again with the same arguments plus that `token` and `summary`, it runs the change again and
commits it only if the summary comes out the same; otherwise it returns a fresh preview.
Running the real change for the preview means the preview refuses exactly what the change
would. Everything Claude creates is marked `created_by="claude"` with its reason (orders,
strategies), and a plan change is logged as a CLAUDE plan event.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from invstr import strategies
from invstr.accounts import day_settings, get_account
from invstr.api.routes_replays import _START_LOCK, launch_replay
from invstr.api.schemas import StartCash, SymbolBody, jsonable
from invstr.data.types import SourceUnavailable, SymbolRef
from invstr.day.replay import replay_days
from invstr.engine.daily_run import RUN_LOCK
from invstr.mcp import confirm
from invstr.mcp.common import find_symbol, today, with_session
from invstr.models import (
    Account,
    Bar,
    HoldingPlan,
    Order,
    PlanExit,
    PlanReview,
    PlanStep,
    Position,
    ResearchNote,
    Symbol,
    WatchlistItem,
)
from invstr.money import D, cash, px, qty_str
from invstr.paper import plans
from invstr.paper.orders import MAX_REASON, OrderRequest, cancel_order, place_order
from invstr.paper.plan_templates import plan_templates
from invstr.paper.replay import STOCK_IDS
from invstr.replays.common import choice_text as replay_choice_text
from invstr.services import research, watchlists
from invstr.services.claude_actions import record_action
from invstr.services.orders import preview_order
from invstr.services.replays import start_any_replay
from invstr.services.strategies import describe_rules, start_day_test, strategy_test_plan
from invstr.services.strategies import start_strategy_test as start_test
from invstr.strategy.text import describe_conditions

CLAUDE = "claude"
WRITES = ToolAnnotations(readOnlyHint=False, destructiveHint=True)
BUSY = "invstr is busy (a daily run or price fetch is in progress); try again shortly"
LINKED = "This account is linked to Wealthsimple; the next import replaces its holdings and cash."
STALE = ("this token is unknown, expired, already used or was issued for other arguments; "
         "preview again")
TWO_STEP = (
    "\n\nTwo steps: call without `token` to get a preview (nothing is saved): a `summary`, "
    "`details`, `warnings` and a `token` valid 10 minutes. Show the owner the summary. To apply, "
    "call again with exactly the same arguments plus `token` and `summary` (the preview's "
    "summary, unchanged). If the result has `changed: true`, something moved since the "
    "preview: show the new summary and confirm with the new token. `reason` (required, at most "
    "200 characters) says why; it is shown next to the change in the app.")


@dataclass
class Preview:
    text: str
    details: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def summary(self) -> str:
        out = self.text + "."
        if self.warnings:
            out += " Warnings: " + "; ".join(w.rstrip(".") for w in self.warnings) + "."
        return out


@dataclass
class Outcome:
    preview: Preview
    result: dict = field(default_factory=dict)
    after_commit: Callable[[], None] | None = None


def _money(v, currency: str = "CAD") -> str:
    """C$1,275.40 / US$12.3456 (4 places only when cents would hide them)."""
    v = D(v)
    sign, v = ("-" if v < 0 else ""), abs(v)
    body = f"{v:,.2f}" if v == v.quantize(Decimal("0.01")) else f"{v:,.4f}"
    return f"{sign}{'US$' if currency == 'USD' else 'C$'}{body}"


def _opt_money(v, currency: str = "CAD") -> str:
    return "none" if v is None else _money(v, currency)


def _limits_text(d) -> str:
    loss = f"{d.max_daily_loss_value}%" if d.max_daily_loss_kind == "PCT" \
        else _money(d.max_daily_loss_value)
    return (f"limits: stop buying at a {loss} daily loss, {d.max_trades_per_day} trades a day, "
            f"{d.max_open_positions} open positions, {d.max_position_pct}% of the account per "
            f"position, no buys after {d.no_buys_after}, {d.slippage_pct}% slippage"
            + (", sell at close" if d.sell_at_close else ""))


def _linked(acc: Account) -> list[str]:
    return [LINKED] if acc.external_ref else []


def _lock_text(s, strategy_id: int) -> str:
    return ("rules locked (it has traded)" if strategies.is_locked(s, strategy_id)
            else "rules editable (it has not traded)")


def _check_reason(reason: str) -> str:
    """The reason, stripped; ToolError if blank or too long."""
    reason = (reason or "").strip()
    if not reason:
        raise ToolError("reason is required: one short line saying why")
    if len(reason) > MAX_REASON:
        raise ToolError(f"reason can be at most {MAX_REASON} characters")
    return reason


def _preview_out(tool: str, args: dict, p: Preview) -> dict:
    return {"preview": True, "summary": p.summary, "details": jsonable(p.details),
            "warnings": p.warnings, "token": confirm.issue(tool, args, p.summary)}


def two_step(state, tool: str, args: dict, token: str | None, summary: str | None,
             act: Callable) -> dict:
    """Preview (`token` None) or confirm a write. `act(s) -> Outcome` makes the change
    (flushing only) and describes it; it runs for the preview too, in a rolled-back session."""
    args["reason"] = _check_reason(args["reason"])  # stripped once; `act` reads args["reason"]
    if token is None:
        if not RUN_LOCK.acquire():
            raise ToolError(BUSY)
        try:
            out = with_session(state, act, commit=False)
        finally:
            RUN_LOCK.release()
        return _preview_out(tool, args, out.preview)
    if summary is None:
        raise ToolError("confirming needs the preview's summary as well as its token")
    if not RUN_LOCK.acquire():
        raise ToolError(BUSY)
    try:
        stored = confirm.take(token, tool, args)
        if stored is None:
            raise ToolError(STALE)
        if summary != stored:
            raise ToolError("the summary does not match the preview's; preview again")

        def apply(s) -> Outcome:
            o = act(s)
            if o.preview.summary == stored:  # the one place every applied write is logged
                record_action(
                    s, tool=tool, summary=stored, reason=args["reason"], now=state.clock(),
                    account_id=args.get("account_id") or o.result.get("account_id"),
                    strategy_id=args.get("strategy_id") or o.result.get("strategy_id"),
                    plan_id=o.result.get("plan_id"))
            return o

        out = with_session(state, apply, commit=lambda o: o.preview.summary == stored)
    finally:
        RUN_LOCK.release()
    if out.preview.summary != stored:
        return {"applied": False, "changed": True, **_preview_out(tool, args, out.preview)}
    if out.after_commit is not None:
        out.after_commit()
    return {"applied": True, "summary": stored, **out.result}


# --- descriptions -------------------------------------------------------------------------


def _trigger_text(t: dict, currency: str) -> str:
    kind = t["kind"]
    if kind == "PRICE":
        return f"price {t['op']} {_money(t['value'], currency)}"
    if kind == "RULES":
        return describe_conditions(t["conditions"])
    if kind == "DATE":
        return f"on {t['on']}"
    return f'after "{t["text"]}"'


def _step_text(kind: str, amount, trigger: dict, currency: str) -> str:
    size = f"{qty_str(amount)} shares" if kind == "SHARES" else _money(amount)
    return f"{size} when {_trigger_text(trigger, currency)}"


def _review_text(on, note: str) -> str:
    return f'{on} "{note}"' if note else str(on)


def _items_changes(what: str, old_rows: list, new_items: list, text_of_row,
                   text_of_item) -> list[str]:
    """`what` added / changed / removed, matching the editor's items to the rows by id."""
    by_id = {r.id: r for r in old_rows}
    out = []
    for x in new_items:
        new = text_of_item(x)
        if x.id is None or x.id not in by_id:
            out.append(f"{what} added: {new}")
        elif (old := text_of_row(by_id[x.id])) != new:
            out.append(f"{what} changed: {old} → {new}")
    kept = {x.id for x in new_items}
    out += [f"{what} removed: {text_of_row(r)}" for r in old_rows if r.id not in kept]
    return out


def _plan_changes(s, plan: HoldingPlan | None, body: plans.PlanBody, sym: Symbol,
                  account_id: int) -> list[str]:
    cur = sym.currency
    out = []
    old_cap = plan.max_value_cad if plan else None
    new_cap = None if body.max_value_cad is None else cash(body.max_value_cad)
    if old_cap != new_cap:
        out.append(f"cap {_opt_money(old_cap)} → {_opt_money(new_cap)}")
    old_loss = plan.max_loss_cad if plan else None
    new_loss = None if body.max_loss_cad is None else cash(body.max_loss_cad)
    if old_loss != new_loss:
        out.append(f"loss limit {_opt_money(old_loss)} → {_opt_money(new_loss)}")
    old_exit = plan.exit_price if plan else None
    new_exit = None if body.exit_price is None else px(body.exit_price)
    if old_exit != new_exit:
        text = f"exit price {_opt_money(old_exit, cur)} → {_opt_money(new_exit, cur)}"
        held = list(s.scalars(select(Position).where(
            Position.account_id == account_id, Position.symbol_id == sym.id,
            Position.status == "OPEN")))
        if new_exit is not None and held:
            n = len(held)
            shares = sum((p.shares for p in held), Decimal(0))
            text += (f" (moves the stop of {n} holding{'' if n == 1 else 's'}, "
                     f"{qty_str(shares)} shares, to {_money(new_exit, cur)})")
        out.append(text)

    def rows(model, *order):
        return [] if plan is None else list(s.scalars(
            select(model).where(model.plan_id == plan.id).order_by(*order)))

    out += _items_changes("exit", rows(PlanExit, PlanExit.position), body.exits,
                          lambda r: f'"{r.text}"', lambda x: f'"{x.text}"')
    out += _items_changes(
        "step", rows(PlanStep, PlanStep.position), body.steps,
        lambda r: _step_text(r.amount_kind, r.amount, r.trigger, cur),
        lambda x: _step_text(x.amount_kind, x.amount, x.trigger.model_dump(mode="json"), cur))
    out += _items_changes(
        "review", rows(PlanReview, PlanReview.on, PlanReview.id), body.reviews,
        lambda r: _review_text(r.on, r.note), lambda x: _review_text(x.on, x.note))
    return out or ["no changes"]


def _order_text(order: Order, sym: Symbol) -> str:
    price = ("at market" if order.order_type == "MARKET"
             else f"at limit {_money(order.limit_price, sym.currency)}")
    return f"{order.side.title()} {qty_str(order.shares)} {sym.ticker} {price}"


def _resolve_listing(state, ticker: str, currency: str) -> SymbolRef:
    """The one listing of `ticker` in `currency` that the app's stock search finds (the search
    the watchlist screen uses); ValueError, naming the candidates, if none or several match."""
    try:
        found = state.symbol_search(ticker)
    except SourceUnavailable as e:
        raise ValueError("stock search is unavailable right now (IBKR gateway not connected); "
                         "try again later") from e
    exact = list({(r.ticker, r.currency, r.exchange, r.con_id): r for r in found
                  if r.ticker.upper() == ticker.upper() and r.currency == currency}.values())
    if len(exact) == 1:
        return exact[0]

    def options(refs) -> str:
        return ", ".join(f"{r.ticker} on {r.exchange or 'unknown exchange'} in {r.currency}"
                         for r in refs[:10])

    if exact:
        raise ValueError(f"{ticker} in {currency} matches several listings ({options(exact)}); "
                         "the app cannot tell them apart, so add it in the app")
    if found:
        raise ValueError(f"no listing of {ticker} in {currency}; the search found: "
                         f"{options(found)}")
    raise ValueError(f"the stock search finds nothing for {ticker}")


# --- the tools ------------------------------------------------------------------------------


class KeyDate(BaseModel):
    date: str = Field(description="ISO date, YYYY-MM-DD")
    text: str = Field(description="What happens that day")


class Source(BaseModel):
    title: str
    url: str = Field(description="http or https link only")


MAX_WATCHLIST_ADD = 50


class StockIn(BaseModel):
    ticker: str = Field(description="Ticker without exchange suffix, e.g. SHOP or AAPL")
    currency: str = Field(description="CAD or USD")


class ResearchNoteIn(BaseModel):
    ticker: str = Field(description="A stock invstr tracks")
    currency: str | None = Field(None, description="CAD or USD, when the ticker has several listings")
    exchange: str | None = Field(None, description="When the ticker has several listings")
    stance: str = Field(description="BULLISH, NEUTRAL or BEARISH")
    summary: str = Field(description="Up to 1,200 characters")
    key_dates: list[KeyDate] = Field(default_factory=list, description="Up to 10")
    risks: list[str] = Field(default_factory=list, description="Up to 10")
    sources: list[Source] = Field(default_factory=list, description="Up to 10")
    context: str = Field("", description='Up to 80 characters, e.g. "morning research"')


def register_write_tools(server: MCPServer, state) -> None:
    def tool(description: str, name: str | None = None):
        return server.tool(name=name, description=description + TWO_STEP, annotations=WRITES)

    @tool("Place a PAPER order (never a real one) in an account: BUY, SELL, SHORT or COVER "
          "`shares` (up to 4 decimal places) of a stored stock, MARKET (fills at the next open) "
          "or LIMIT with `limit_price`, DAY or GTC. A BUY gets a stop `stop_pct` % below the "
          "fill (default: the account's stop %) and opens its own holding. A SHORT (the "
          "account must have shorting on) sells borrowed shares: the sale value is held as "
          "collateral with extra margin from cash, borrow fees are charged daily, and its stop "
          "is `stop_pct` % above the fill (default: the account's short stop %). A SELL (of a "
          "long) or a COVER (buys a short back) needs the `position_id` of the holding (see "
          "get_account). A stock is held one way only: no short beside a long, no buy beside "
          "a short. The preview shows the estimated cost in CAD (commission and FX included) "
          "and the app's warnings (risk limit, concentration, short cap, plan cap, cash).")
    def place_paper_order(account_id: int, ticker_or_symbol_id: int | str, side: str,
                          shares: Decimal, reason: str, order_type: str = "MARKET",
                          limit_price: Decimal | None = None, tif: str = "DAY",
                          stop_pct: Decimal | None = None, position_id: int | None = None,
                          token: str | None = None, summary: str | None = None) -> dict:
        args = {"account_id": account_id, "ticker_or_symbol_id": ticker_or_symbol_id, "side": side,
                "shares": shares, "order_type": order_type, "limit_price": limit_price, "tif": tif,
                "stop_pct": stop_pct, "position_id": position_id, "reason": reason}

        def act(s) -> Outcome:
            acc = get_account(s, account_id)
            if acc.kind != "INVESTING":
                raise ValueError("day-trading accounts use bracket orders")
            sym = find_symbol(s, ticker_or_symbol_id)
            side_ = side.upper()
            opening = side_ in ("BUY", "SHORT")
            if stop_pct is not None and not opening:
                raise ValueError("stop_pct is only for BUY and SHORT orders")
            req = OrderRequest(side=side_, symbol_id=sym.id, shares=shares,
                               order_type=order_type.upper(), limit_price=limit_price,
                               tif=tif.upper(), stop_mode="PCT", stop_value=stop_pct,
                               position_id=position_id, created_by=CLAUDE, reason=args["reason"])
            pv = preview_order(s, account_id, req, today=today(state))
            cur = sym.currency
            held = ""
            if not opening and (pos := s.get(Position, position_id or 0)) is not None \
                    and pos.account_id == account_id and pos.status == "OPEN":
                held = f" (of {qty_str(pos.shares)} held)"
            order = place_order(s, req, account_id=account_id, now=state.clock())
            if req.order_type == "MARKET":
                when = f"at market, next open ({order.fill_on})"
            else:
                tif_text = "good till cancelled" if req.tif == "GTC" else "for the day"
                when = (f"at limit {_money(px(req.limit_price), cur)}, {tif_text}, "
                        f"from {order.fill_on}")
            text = (f"{req.side.title()} {qty_str(req.shares)} {sym.ticker}{held} in {acc.name} "
                    f"{when}; ")
            if side_ == "SHORT":
                text += (f"proceeds {_money(pv['short']['proceeds'], cur)} held as collateral, "
                         f"margin {_money(pv['short']['margin'], cur)}, est. "
                         f"{_money(pv['total_cad'])} from cash")
            elif side_ == "BUY":
                text += f"est. {_money(pv['total_cad'])}"
            elif side_ == "SELL":
                text += f"est. proceeds {_money(-D(pv['total_cad']))}"
            else:
                text += f"est. cost {_money(pv['total_cad'])}"
                if pv["cover"] is not None:
                    text += f"; profit if filled {_money(pv['cover']['profit'], cur)}"
            if opening:
                pct = qty_str(stop_pct if stop_pct is not None else pv["default_stop_pct"])
                text += f"; stop {pct}%"
                if pv["stop_price"] is not None:
                    text += f" ({_money(pv['stop_price'], cur)})"
            return Outcome(Preview(text, pv, pv["warnings"] + _linked(acc)),
                           {"order_id": order.id, "fill_on": order.fill_on})

        return jsonable(two_step(state, "place_paper_order", args, token, summary, act))

    @tool("Cancel a PENDING paper order of an account (see get_account's pending_orders).")
    def cancel_paper_order(account_id: int, order_id: int, reason: str,
                           token: str | None = None, summary: str | None = None) -> dict:
        args = {"account_id": account_id, "order_id": order_id, "reason": reason}

        def act(s) -> Outcome:
            acc = get_account(s, account_id)
            order = s.get(Order, order_id)
            if order is None or order.account_id != account_id or order.status != "PENDING":
                raise ValueError(f"order {order_id} is not pending in this account")
            text = (f"Cancel order {order.id} in {acc.name}: "
                    f"{_order_text(order, s.get(Symbol, order.symbol_id))}, "
                    f"fills from {order.fill_on}")
            cancel_order(s, order_id, account_id=account_id)
            return Outcome(Preview(text, warnings=_linked(acc)), {"order_id": order_id})

        return jsonable(two_step(state, "cancel_paper_order", args, token, summary, act))

    @tool("Create a strategy (active at once). `definition` is like list_strategies' "
          "definition: buy_all (all must hold), sell_any (any one sells), stop_pct. It trades "
          "only in accounts it is assigned to, and buys only the stocks each account chose "
          "(its watchlists and morning scan picks, see get_account); start_strategy_test gives "
          "it its own account. "
          "`kind` DAY creates a day-trading strategy: `definition` has markets, "
          "bar_minutes, entry_from / entry_until (HH:MM), buy_all / sell_any rules on intraday "
          "indicators, a stop and a target (copy the shape from list_strategies' DAY "
          "definitions). Day strategies are paused until a test or the owner starts them.")
    def create_strategy(name: str, definition: dict, reason: str, kind: str = "INVESTING",
                        token: str | None = None, summary: str | None = None) -> dict:
        args = {"name": name, "definition": definition, "kind": kind, "reason": reason}

        def act(s) -> Outcome:
            st = strategies.create_strategy(s, name=name, definition=definition,
                                            created_by=CLAUDE, reason=args["reason"],
                                            kind=kind.upper())
            rules = describe_rules(st.kind, st.definition)
            text = (f'Create strategy "{st.name}": {rules}; '
                    f"buys the stocks of the accounts it is assigned to · {_lock_text(s, st.id)}")
            return Outcome(Preview(text, {"rules": rules, "definition": st.definition}),
                           {"strategy_id": st.id})

        return jsonable(two_step(state, "create_strategy", args, token, summary, act))

    @tool("Edit a strategy: its name and/or rules (`definition`); leave out what stays. Rules "
          "of a strategy that has traded (locked) cannot change: duplicate it instead. The "
          "stocks it buys are each account's choice (see get_account), not the strategy's.")
    def update_strategy(strategy_id: int, reason: str, name: str | None = None,
                        definition: dict | None = None,
                        token: str | None = None, summary: str | None = None) -> dict:
        args = {"strategy_id": strategy_id, "name": name, "definition": definition,
                "reason": reason}

        def act(s) -> Outcome:
            st = strategies.get_strategy(s, strategy_id)
            old_name, old_rules = st.name, describe_rules(st.kind, st.definition)
            strategies.update_strategy(s, strategy_id, name=name, definition=definition)
            changes = []
            if st.name != old_name:
                changes.append(f'rename to "{st.name}"')
            rules = describe_rules(st.kind, st.definition)
            if rules != old_rules:
                changes.append(f"rules {old_rules} → {rules}")
            if not changes:
                raise ValueError("nothing would change")
            text = (f'Edit strategy "{old_name}": ' + "; ".join(changes)
                    + f" · {_lock_text(s, st.id)}")
            locked = strategies.is_locked(s, st.id)
            return Outcome(Preview(text, {"rules": rules, "locked": locked}),
                           {"strategy_id": st.id})

        return jsonable(two_step(state, "update_strategy", args, token, summary, act))

    @tool("Duplicate a strategy (same rules and watchlists, named \"... (copy)\"), e.g. to "
          "change the rules of one that has traded.")
    def duplicate_strategy(strategy_id: int, reason: str, token: str | None = None,
                           summary: str | None = None) -> dict:
        args = {"strategy_id": strategy_id, "reason": reason}

        def act(s) -> Outcome:
            src = strategies.get_strategy(s, strategy_id)
            st = strategies.duplicate_strategy(s, strategy_id, created_by=CLAUDE, reason=args["reason"])
            rules = describe_rules(st.kind, st.definition)
            text = (f'Duplicate strategy "{src.name}" as "{st.name}": {rules} · '
                    f"{_lock_text(s, src.id)} (the copy is editable)")
            return Outcome(Preview(text, {"rules": rules}), {"strategy_id": st.id})

        return jsonable(two_step(state, "duplicate_strategy", args, token, summary, act))

    @tool("Pause (`active` false: no new signals or buys) or resume (`active` true) a strategy.")
    def set_strategy_active(strategy_id: int, active: bool, reason: str,
                            token: str | None = None, summary: str | None = None) -> dict:
        args = {"strategy_id": strategy_id, "active": active, "reason": reason}

        def act(s) -> Outcome:
            st = strategies.get_strategy(s, strategy_id)
            if st.active == active:
                raise ValueError(f'strategy "{st.name}" is already '
                                 f"{'active' if active else 'paused'}")
            strategies.update_strategy(s, strategy_id, active=active)
            text = (f'{"Resume" if active else "Pause"} strategy "{st.name}" · '
                    f"{_lock_text(s, st.id)}")
            return Outcome(Preview(text), {"strategy_id": st.id})

        return jsonable(two_step(state, "set_strategy_active", args, token, summary, act))

    @tool("Archive a strategy: it stops and leaves the strategy list (the owner can restore "
          "it). Its holdings and history stay.")
    def archive_strategy(strategy_id: int, reason: str, token: str | None = None,
                         summary: str | None = None) -> dict:
        args = {"strategy_id": strategy_id, "reason": reason}

        def act(s) -> Outcome:
            st = strategies.get_strategy(s, strategy_id)
            if st.archived:
                raise ValueError(f'strategy "{st.name}" is already archived')
            strategies.archive_strategy(s, strategy_id)
            text = f'Archive strategy "{st.name}" · {_lock_text(s, st.id)}'
            return Outcome(Preview(text), {"strategy_id": st.id})

        return jsonable(two_step(state, "archive_strategy", args, token, summary, act))

    @tool("Start a strategy test: a new paper account running only this strategy with auto "
          "trading on, named `name` (default: the strategy's) with `starting_cash_cad` "
          "(default: the app's starting cash). A DAY strategy gets a day-trading account with "
          "C$25,000 + US$25,000 and the day limits (no `starting_cash_cad`); a paused one is "
          "activated. Compare tests with compare_strategies.")
    def start_strategy_test(strategy_id: int, reason: str, name: str | None = None,
                            starting_cash_cad: Decimal | None = None, token: str | None = None,
                            summary: str | None = None) -> dict:
        args = {"strategy_id": strategy_id, "name": name, "starting_cash_cad": starting_cash_cad,
                "reason": reason}

        def _day_test(s) -> Outcome:
            if starting_cash_cad is not None:
                raise ValueError("day tests start with C$25,000 + US$25,000")
            st, was_active = strategies.get_strategy(s, strategy_id), None
            was_active = st.active
            acc, _ = start_day_test(s, strategy_id, name=name, today=today(state))
            text = (f'Start a day-trading test of strategy "{st.name}": new account "{acc.name}" '
                    f"with C$25,000 + US$25,000, auto trading on; "
                    f"{_limits_text(day_settings(s, acc.id))}")
            if not was_active:
                text += f'; the paused strategy "{st.name}" will be activated'
            return Outcome(Preview(text, {"activates": not was_active}),
                           {"account_id": acc.id, "name": acc.name})

        def act(s) -> Outcome:
            if strategies.get_strategy(s, strategy_id).kind == "DAY":
                return _day_test(s)
            st, _, cash_cad = strategy_test_plan(s, strategy_id, name=name,
                                                 starting_cash_cad=starting_cash_cad)
            acc = start_test(s, strategy_id, name=name, starting_cash_cad=starting_cash_cad,
                             today=today(state))
            text = (f'Start a test of strategy "{st.name}": new paper account "{acc.name}" '
                    f"with {_money(cash_cad)}, auto trading on · "
                    f"{_lock_text(s, st.id)}")
            return Outcome(Preview(text), {"account_id": acc.id, "name": acc.name})

        return jsonable(two_step(state, "start_strategy_test", args, token, summary, act))

    @tool("Replay a strategy over the past: a DAY strategy over its last `days` sessions "
          "(default 20, max 60) on stored 1-minute prices, an INVESTING strategy over the last "
          "`months` months (default 6, max 36) on daily prices. A hidden REPLAY account with "
          "C$25,000 + US$25,000 (investing: `cash_cad` / `cash_usd`) and the default settings "
          "(or those of the account `account_id`, of the same kind) trades it in the "
          "background; read the result with list_replays / get_replay. Its stocks, chosen like "
          "an account's (what's left out comes from `account_id`'s choice, else every "
          "watchlist with the scan off for investing, on in the strategy's markets with 20 "
          "picks for day): `watchlists_all` (every watchlist) or `watchlist_ids`; "
          "`scan_on` with `scan_markets` (US, CA) and `scan_top_n` (1-50 picks a day per "
          "market), each replayed day's morning scan picks rebuilt from past prices over the "
          "S&P 500 + TSX 60 and past live picks; `broader` adds the S&P 500 + TSX 60 for the "
          "whole replay (the scan or the broader list makes getting prices take longer). Only "
          "one replay runs at a time. A replay is an estimate.",
          name="start_replay")
    def start_replay_tool(strategy_id: int, reason: str, days: int = 20, months: int = 6,
                          cash_cad: StartCash | None = None,
                          cash_usd: StartCash | None = None, account_id: int | None = None,
                          watchlists_all: bool | None = None,
                          watchlist_ids: list[int] | None = None, scan_on: bool | None = None,
                          scan_markets: list[str] | None = None,
                          scan_top_n: int | None = None, broader: bool | None = None,
                          token: str | None = None, summary: str | None = None) -> dict:
        choice = {"watchlists_all": watchlists_all, "watchlist_ids": watchlist_ids,
                  "scan_on": scan_on, "scan_markets": scan_markets, "scan_top_n": scan_top_n,
                  "broader": broader}
        args = {"strategy_id": strategy_id, "days": days, "months": months, **choice,
                "cash_cad": str(cash_cad) if cash_cad is not None else None,
                "cash_usd": str(cash_usd) if cash_usd is not None else None,
                "account_id": account_id, "reason": reason}

        def act(s) -> Outcome:
            with _START_LOCK:  # same one-at-a-time check as the API
                rep = start_any_replay(
                    s, strategy_id, today=today(state), sources=state.replay_sources,
                    days=days, months=months, cash_cad=cash_cad, cash_usd=cash_usd,
                    account_id=account_id, created_by=CLAUDE, reason=args["reason"],
                    **choice)
            st = strategies.get_strategy(s, strategy_id)
            settings = (f"the settings of {get_account(s, account_id).name}"
                        if account_id is not None else "the default settings")
            if rep.kind == "DAY":
                n = len(replay_days(st, today(state), state.replay_sources, days))
                cut = rep.source_note.split(";")[0] if rep.source_note else ""
                period = f"over {n} of {days} days" + (f" ({cut})" if cut else "")
                cash_text = "C$25,000 + US$25,000"
            else:
                unit = "month" if rep.months == 1 else "months"
                period = f"over {rep.months} {unit} ({rep.start} to {rep.end})"
                cash_text = f"{_money(rep.cash_cad)} + {_money(rep.cash_usd, 'USD')}"
            stock_text = replay_choice_text(s, rep)
            if rep.kind == "INVESTING":
                n_fixed = len(rep.definition.get(STOCK_IDS, []))
                stock_text += f" ({n_fixed} fixed {'stock' if n_fixed == 1 else 'stocks'})"
            text = (f'{rep.kind.capitalize()} replay "{st.name}" {period} with {cash_text} and '
                    f"{settings}; stocks: {stock_text}")
            return Outcome(Preview(text, {"first_day": rep.start, "last_day": rep.end}),
                           {"replay_id": rep.id},
                           after_commit=lambda: launch_replay(state, rep.id))

        return jsonable(two_step(state, "start_replay", args, token, summary, act))

    @tool("Create or replace the holding plan for a stock in an account, from `body` (shaped "
          "like list_plans' plan: max_value_cad, max_loss_cad, exit_price, exits [{id?, text}], "
          "steps [{id?, amount_kind SHARES|CAD, amount, trigger}], reviews [{id?, on, note}]; "
          "keep an item's id to keep it, items left out are removed) or from a ready-made "
          "`template_key` (hold, confirmation, schedule, events, mixed; built from the current "
          "holding). Give one of the two. A new exit price moves the stop of every holding of "
          "the stock in the account.")
    def save_plan(account_id: int, ticker_or_symbol_id: int | str, reason: str,
                  body: dict | None = None, template_key: str | None = None,
                  token: str | None = None, summary: str | None = None) -> dict:
        args = {"account_id": account_id, "ticker_or_symbol_id": ticker_or_symbol_id, "body": body,
                "template_key": template_key, "reason": reason}

        def act(s) -> Outcome:
            acc = get_account(s, account_id)
            sym = find_symbol(s, ticker_or_symbol_id)
            d = today(state)
            if (body is None) == (template_key is None):
                raise ValueError("give either body or template_key")
            data = body
            if template_key is not None:
                found = plan_templates(s, account_id=account_id, symbol_id=sym.id, today=d)
                if not found:
                    raise ValueError(f"no templates: the account holds no {sym.ticker} or it "
                                     "has no price yet")
                by_key = {t["key"]: t["body"] for t in found}
                if template_key not in by_key:
                    raise ValueError(f"unknown template_key {template_key!r}; "
                                     f"choose from {', '.join(by_key)}")
                data = by_key[template_key]
            parsed = plans.parse_body(data)
            plan = s.scalar(select(HoldingPlan).where(HoldingPlan.account_id == account_id,
                                                      HoldingPlan.symbol_id == sym.id))
            changes = _plan_changes(s, plan, parsed, sym, account_id)
            head = (f"Create a plan for {sym.ticker} in {acc.name}" if plan is None
                    else f"Edit the {sym.ticker} plan in {acc.name}")
            if plan is None:
                plan = plans.create_plan(s, account_id=account_id, symbol_id=sym.id, today=d)
            plans.save_plan(s, plan.id, parsed, today=d)
            plans.log_claude(s, plan, args["reason"], today=d)
            s.flush()
            return Outcome(Preview(f"{head}: " + "; ".join(changes),
                                   {"body": parsed.model_dump(mode="json")}, _linked(acc)),
                           {"plan_id": plan.id})

        return jsonable(two_step(state, "save_plan", args, token, summary, act))

    @tool("Save research notes (1 to 20, each for one stock invstr tracks) so they show in "
          "the app next to the stock. Each note has a ticker (plus `currency` or `exchange` "
          "when the ticker has several listings), a stance, a short summary, key dates, risks "
          "and http(s) sources. New notes keep the older ones. Unknown tickers are refused.")
    def save_research(notes: list[ResearchNoteIn], reason: str, token: str | None = None,
                      summary: str | None = None) -> dict:
        args = {"notes": [n.model_dump(mode="json") for n in notes], "reason": reason}

        def act(s) -> Outcome:
            rows = research.add_notes(s, args["notes"], reason=args["reason"])
            names = ", ".join(f"{s.get(Symbol, r.symbol_id).ticker} {r.stance.lower()}"
                              for r in rows)
            n = len(rows)
            return Outcome(Preview(f"Save {n} research note{'' if n == 1 else 's'}: {names}"),
                           {"note_ids": [r.id for r in rows]})

        return jsonable(two_step(state, "save_research", args, token, summary, act))

    @tool("Delete one research note by its `id` (from get_research), e.g. one that is wrong "
          "or superseded. The stock's other notes stay.")
    def delete_research_note(note_id: int, reason: str, token: str | None = None,
                             summary: str | None = None) -> dict:
        args = {"note_id": note_id, "reason": reason}

        def act(s) -> Outcome:
            n = s.get(ResearchNote, note_id)
            if n is None:
                raise LookupError(f"research note {note_id} not found")
            sym = s.get(Symbol, n.symbol_id)
            text = (f"Delete the {n.stance.lower()} research note on {sym.ticker} "
                    f"({sym.currency}) of {n.created_at.date().isoformat()}")
            if n.context:
                text += f' ("{n.context}")'
            research.delete_note(s, note_id)
            return Outcome(Preview(text), {"note_id": note_id, "symbol_id": sym.id})

        return jsonable(two_step(state, "delete_research_note", args, token, summary, act))

    @tool("Add 1 to 50 stocks to a watchlist (ids from list_watchlists), each by `ticker` and "
          "`currency` (CAD or USD). A stock invstr already tracks is used as is; a new one is "
          "looked up with the app's stock search (as in the watchlist screen) and must match "
          "exactly one listing. Stocks that can't be added (no or several listings, already on "
          "the list) are left out and named in the warnings; if none can be added the call is "
          "refused. Stocks new to invstr have their price history fetched in the background.")
    def add_to_watchlist(watchlist_id: int, stocks: list[StockIn], reason: str,
                         token: str | None = None, summary: str | None = None) -> dict:
        if not 1 <= len(stocks) <= MAX_WATCHLIST_ADD:
            raise ToolError(f"give 1 to {MAX_WATCHLIST_ADD} stocks")
        args = {"watchlist_id": watchlist_id,
                "stocks": [st.model_dump(mode="json") for st in stocks], "reason": reason}

        def act(s) -> Outcome:
            wl = watchlists.get_watchlist(s, watchlist_id)
            added: list[Symbol] = []
            skipped: list[str] = []
            seen: set[tuple[str, str]] = set()
            for st in args["stocks"]:
                ticker, ccy = st["ticker"].strip().upper(), st["currency"].strip().upper()
                if (ticker, ccy) in seen:
                    continue
                seen.add((ticker, ccy))
                try:
                    body = SymbolBody(ticker=ticker, currency=ccy)
                except ValueError:
                    skipped.append(f"{ticker or '(blank)'} {ccy or '(blank)'}: not a valid "
                                   "ticker and currency (CAD or USD)")
                    continue
                sym = s.scalar(select(Symbol).where(Symbol.ticker == body.ticker,
                                                    Symbol.currency == body.currency))
                if sym is None:
                    try:
                        ref = _resolve_listing(state, body.ticker, body.currency)
                    except ValueError as e:
                        skipped.append(f"{body.ticker} {body.currency}: {e}")
                        continue
                    sym = watchlists.find_or_create_symbol(s, ref.ticker, ref.currency,
                                                           ref.exchange, ref.con_id)
                if not watchlists.add_to_watchlist(s, wl, sym):
                    skipped.append(f"{sym.ticker} {sym.currency}: already on this watchlist")
                    continue
                added.append(sym)
            if not added:
                raise ValueError("nothing to add: " + "; ".join(skipped))
            fetch = [x for x in added if s.scalar(
                select(Bar.date).where(Bar.symbol_id == x.id).limit(1)) is None]

            def label(x: Symbol) -> str:
                return f"{x.ticker} ({x.exchange}, {x.currency})" if x.exchange \
                    else f"{x.ticker} ({x.currency})"

            n = len(added)
            text = (f'Add {n} stock{"" if n == 1 else "s"} to watchlist "{wl.name}": '
                    + ", ".join(label(x) for x in added)
                    + ("; prices will be fetched for " + ", ".join(x.ticker for x in fetch)
                       if fetch else "; their prices are already stored"))
            ids = [x.id for x in added]
            return Outcome(Preview(text, warnings=skipped),
                           {"watchlist_id": wl.id, "symbol_ids": ids},
                           after_commit=lambda: watchlists.start_backfill(state, ids))

        return jsonable(two_step(state, "add_to_watchlist", args, token, summary, act))

    @tool("Create an empty watchlist named `name` (unique, up to 100 characters). Add stocks "
          "with add_to_watchlist. Accounts set to all watchlists buy from it at once; others "
          "only once the owner ticks it in the app.")
    def create_watchlist(name: str, reason: str, token: str | None = None,
                         summary: str | None = None) -> dict:
        args = {"name": name, "reason": reason}

        def act(s) -> Outcome:
            wl = watchlists.create_watchlist(s, name)
            every = [a.name for a in s.scalars(select(Account).where(
                Account.kind != "REPLAY", Account.watchlists_all.is_(True)).order_by(Account.id))]
            text = f'Create watchlist "{wl.name}"' + (
                "; accounts on all watchlists will buy from it: " + ", ".join(every)
                if every else "")
            return Outcome(Preview(text), {"watchlist_id": wl.id})

        return jsonable(two_step(state, "create_watchlist", args, token, summary, act))

    @tool("Delete a watchlist. Its stocks stay in invstr with their prices, holdings and "
          "research; accounts that chose it stop buying from it.")
    def delete_watchlist(watchlist_id: int, reason: str, token: str | None = None,
                         summary: str | None = None) -> dict:
        args = {"watchlist_id": watchlist_id, "reason": reason}

        def act(s) -> Outcome:
            wl = watchlists.get_watchlist(s, watchlist_id)
            name = wl.name
            n = s.scalar(select(func.count()).select_from(WatchlistItem).where(
                WatchlistItem.watchlist_id == wl.id))
            ticking = watchlists.accounts_ticking(s, wl)
            warnings = []
            for a in ticking:
                if a.watchlist_ids == [wl.id]:
                    warnings.append(f'"{a.name}" chose only this watchlist'
                                    + (", so it will buy only morning scan picks"
                                       if a.scan_on else ", so its strategies will buy nothing"))
            watchlists.delete_watchlist(s, wl)
            text = (f'Delete watchlist "{name}" ({n} stock{"" if n == 1 else "s"})'
                    + ("; accounts that chose it: " + ", ".join(a.name for a in ticking)
                       if ticking else ""))
            return Outcome(Preview(text, warnings=warnings), {"watchlist_id": watchlist_id})

        return jsonable(two_step(state, "delete_watchlist", args, token, summary, act))

    @tool("Take a stock off a watchlist.")
    def remove_from_watchlist(watchlist_id: int, ticker_or_symbol_id: int | str, reason: str,
                              token: str | None = None, summary: str | None = None) -> dict:
        args = {"watchlist_id": watchlist_id, "ticker_or_symbol_id": ticker_or_symbol_id,
                "reason": reason}

        def act(s) -> Outcome:
            wl = watchlists.get_watchlist(s, watchlist_id)
            sym = find_symbol(s, ticker_or_symbol_id)
            watchlists.remove_from_watchlist(s, wl, sym.id)
            text = f'Remove {sym.ticker} ({sym.currency}) from watchlist "{wl.name}"'
            return Outcome(Preview(text), {"watchlist_id": wl.id, "symbol_id": sym.id})

        return jsonable(two_step(state, "remove_from_watchlist", args, token, summary, act))

