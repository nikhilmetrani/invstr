"""Daily signal generation and funding flags. Only flushes; the caller owns the transaction."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import pandas as pd
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from invstr.account_stocks import stocks_for
from invstr.accounts import account_settings, account_strategy_ids
from invstr.data.store import get_frame
from invstr.day.text import describe_day_strategy
from invstr.direction import (
    CLOSE_SIDE,
    CLOSING_SIDES,
    DIRECTION_OF,
    OPEN_SIDE,
    OPENING_SIDES,
    short_margin,
)
from invstr.fees import cad_needed_for_usd, fx_fee_of
from invstr.models import (
    Account,
    AccountStrategy,
    DayReplay,
    Order,
    Position,
    Signal,
    SignalAction,
    Strategy,
    Symbol,
    WatchlistItem,
)
from invstr.money import D, cash, px
from invstr.paper.cash import reserved, spendable
from invstr.paper.orders import NO_CASH, max_affordable_shares, max_short_shares
from invstr.paper.positions import exposure_for_symbol
from invstr.paper.valuation import account_value, fx_on_or_before, short_room_cad
from invstr.sizing import Sizing, SizingInput, size_position
from invstr.strategy.rules import (
    StrategyDef,
    buy_mask,
    condition_mask,
    operand_series,
    sell_mask,
    strength,
)
from invstr.strategy.text import describe_condition_is, describe_conditions

NO_ROOM = "no room under risk limits"
SHORTING_OFF_NOTE = "shorting is off"


def universe(s: Session) -> list[Symbol]:
    """Every symbol on any watchlist."""
    return list(s.scalars(
        select(Symbol)
        .where(Symbol.id.in_(select(WatchlistItem.symbol_id)))
        .order_by(Symbol.id)
    ))


def strategy_stop_pct(s: Session, strategy_id: int) -> Decimal:
    """The strategy's stop %, from its definition."""
    st = s.get(Strategy, strategy_id)
    return D(f"{StrategyDef.model_validate(st.definition).stop_pct:g}")


def signal_stop_pct(s: Session, sig: Signal) -> Decimal:
    """The stop % of the signal's strategy: a replay signal's from the definition the replay
    started with, a live one's from the strategy."""
    if sig.replay_id is not None:
        rep = s.get(DayReplay, sig.replay_id)
        if rep is not None and rep.definition is not None:
            return D(f"{StrategyDef.model_validate(rep.definition).stop_pct:g}")
    return strategy_stop_pct(s, sig.strategy_id)


def _upsert(s: Session, d: date, strategy_id: int, symbol_id: int, side: str, *, close: Decimal,
            indicator_value: float | None, rank_score: float, late: bool,
            position_id: int | None, replay_id: int | None = None) -> Signal:
    """Entries (BUY or SHORT) are keyed by (strategy, symbol), exits (SELL or COVER) by
    (strategy, position), within live signals (`replay_id` None) or one replay's, as the
    unique indexes are: a rerun after a strategy's direction changed turns the day's BUY
    into a SHORT rather than adding one."""
    opening = side in OPENING_SIDES
    key = [Signal.strategy_id == strategy_id,
           Signal.side.in_(OPENING_SIDES if opening else CLOSING_SIDES),
           Signal.replay_id.is_(None) if replay_id is None else Signal.replay_id == replay_id]
    key.append(Signal.symbol_id == symbol_id if opening else Signal.position_id == position_id)
    sig = s.scalar(select(Signal).where(Signal.run_date == d, *key))
    if sig is None:
        sig = Signal(run_date=d, strategy_id=strategy_id, symbol_id=symbol_id, side=side,
                     status="NEW", position_id=position_id, replay_id=replay_id)
        s.add(sig)
    # A rerun refreshes the numbers but never changes who acted on it (SignalAction).
    sig.side = side
    sig.close = close
    sig.indicator_value = indicator_value
    sig.rank_score = rank_score
    sig.late = late
    s.flush()
    s.execute(
        update(Signal)
        .where(Signal.run_date < d, Signal.status == "NEW", *key)
        .values(status="SUPERSEDED")
        .execution_options(synchronize_session="fetch")
    )
    return sig


def _num(x) -> float | None:
    f = float(x)
    return None if math.isnan(f) else f


def strategy_series(sd: StrategyDef, df: pd.DataFrame) -> pd.DataFrame:
    """`buy`, `sell`, `rank` (NaN when not defined) and `ind` (the first buy operand) for
    every row of `df`, with the live masks. Indicators are causal, so row d depends only on
    rows up to d and equals the live check on a frame ending at d."""
    return pd.DataFrame({
        "buy": buy_mask(sd, df).astype(bool),
        "sell": sell_mask(sd, df).astype(bool),
        "rank": strength(sd, df).astype(float),
        "ind": operand_series(sd.buy_all[0].left, df).astype(float),
    }, index=df.index)


def replay_signals(s: Session, d: date, *, replay_id: int, strategy_id: int, sd: StrategyDef,
                   account_id: int, series: dict[int, pd.DataFrame]) -> list[Signal]:
    """The replay's signals for day `d`, from precomputed `series` (symbol id -> frame):
    an entry (BUY, or SHORT for a short strategy) per stock that enters on `d` with a finite
    rank, an exit (SELL or COVER) per OPEN position of the account owned by the strategy in
    its direction (no PENDING exit) whose stock exits on `d`. Flushes."""
    out: list[Signal] = []
    entry, exit_ = OPEN_SIDE[sd.direction], CLOSE_SIDE[sd.direction]
    bar_close = {}

    def row(sid: int):
        df = series.get(sid)
        return df.loc[d] if df is not None and d in df.index else None

    def close_of(sid: int) -> Decimal:
        if sid not in bar_close:
            bar_close[sid] = px(D(str(get_frame(s, sid, d, lookback=1).loc[d, "close"])))
        return bar_close[sid]

    for sid in sorted(series):
        r = row(sid)
        if r is None or not bool(r["buy"]):
            continue
        rank = _num(r["rank"])
        if rank is None:
            continue
        out.append(_upsert(s, d, strategy_id, sid, entry, close=close_of(sid),
                           indicator_value=_num(r["ind"]), rank_score=rank, late=False,
                           position_id=None, replay_id=replay_id))
    pending = set(s.scalars(select(Order.position_id).where(
        Order.account_id == account_id, Order.status == "PENDING",
        Order.side.in_(CLOSING_SIDES), Order.position_id.is_not(None))))
    for pos in s.scalars(select(Position).where(
            Position.account_id == account_id, Position.status == "OPEN",
            Position.strategy_id == strategy_id, Position.direction == sd.direction)
            .order_by(Position.id)):
        r = row(pos.symbol_id)
        if pos.id in pending or r is None or not bool(r["sell"]):
            continue
        out.append(_upsert(s, d, strategy_id, pos.symbol_id, exit_, close=close_of(pos.symbol_id),
                           indicator_value=_num(r["ind"]), rank_score=0.0, late=False,
                           position_id=pos.id, replay_id=replay_id))
    return out


def generate_signals(s: Session, d: date, *, late: bool) -> list[Signal]:
    """Account-agnostic signals. Entries (BUY, or SHORT for a short strategy) ignore holdings
    (visible_signals hides per account); exits (SELL or COVER) are per open position of the
    strategy's direction, plus one per assigned long strategy for imported holdings.

    Every strategy is visited. Only active ones assigned to an account enter (nobody sees the
    entries of an unassigned strategy), only in the stocks of the accounts it is assigned to
    (the union of their `stocks_for` on `d` in its direction), and only active long ones sell
    imported holdings; paused and archived strategies still close the positions they own."""
    out: list[Signal] = []
    strategies = list(s.scalars(select(Strategy).where(Strategy.kind == "INVESTING")
                                .order_by(Strategy.id)))
    pending_sell_pos = set(s.scalars(select(Order.position_id).where(
        Order.status == "PENDING", Order.side.in_(CLOSING_SIDES),
        Order.position_id.is_not(None))))
    open_positions = list(s.scalars(
        select(Position).join(Account, Account.id == Position.account_id)
        .where(Position.status == "OPEN", Account.kind != "REPLAY").order_by(Position.id)))
    assigned: dict[int, set[int]] = {}
    for acct, sid in s.execute(  # live accounts only: a replay's assignment is not live use
            select(AccountStrategy.account_id, AccountStrategy.strategy_id)
            .join(Account, Account.id == AccountStrategy.account_id)
            .where(Account.kind != "REPLAY")):
        assigned.setdefault(acct, set()).add(sid)
    accounts = list(s.scalars(select(Account).where(
        Account.id.in_(assigned), Account.kind == "INVESTING")))
    stocks: dict[str, dict[int, set[int]]] = {}  # direction -> account id -> stocks

    def stocks_of(direction: str) -> dict[int, set[int]]:
        if direction not in stocks:
            stocks[direction] = {acc.id: stocks_for(s, acc, d, direction=direction)
                                 for acc in accounts}
        return stocks[direction]

    for st in strategies:
        sd = StrategyDef.model_validate(st.definition)
        first_left = sd.buy_all[0].left
        entry, exit_ = OPEN_SIDE[sd.direction], CLOSE_SIDE[sd.direction]

        candidates: set[int] = set()
        if st.active:
            for acct, ids in assigned.items():
                if st.id in ids:
                    candidates |= stocks_of(sd.direction).get(acct, set())
        for sym_id in sorted(candidates):
            sym = s.get(Symbol, sym_id)
            df = get_frame(s, sym.id, d)
            if d not in df.index:
                continue
            if not bool(buy_mask(sd, df).loc[d]):
                continue
            rank = _num(strength(sd, df).loc[d])
            if rank is None:
                continue
            ind = _num(operand_series(first_left, df).loc[d])
            out.append(_upsert(
                s, d, st.id, sym.id, entry, close=px(D(str(df.loc[d, "close"]))),
                indicator_value=ind, rank_score=rank, late=late, position_id=None))

        for pos in open_positions:
            if pos.direction != sd.direction:
                continue
            owns = pos.strategy_id == st.id
            imported = (st.active and sd.direction == "LONG" and pos.source == "IMPORT"
                        and st.id in assigned.get(pos.account_id, set()))
            if not (owns or imported) or pos.id in pending_sell_pos:
                continue
            df = get_frame(s, pos.symbol_id, d)
            if d not in df.index or not bool(sell_mask(sd, df).loc[d]):
                continue
            ind = _num(operand_series(first_left, df).loc[d])
            out.append(_upsert(
                s, d, st.id, pos.symbol_id, exit_, close=px(D(str(df.loc[d, "close"]))),
                indicator_value=ind, rank_score=0.0, late=late, position_id=pos.id))
    return out


def _shown(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _condition_checks(df: pd.DataFrame, raws: list[dict], conditions, text_of,
                      flag: str) -> list[dict] | None:
    """[{text, value, <flag>}] for each condition on the last row of `df` (`value` is the left
    side, with " vs <right>" for an indicator right side); None when the frame is empty or a
    value is missing."""
    if df.empty:
        return None
    d = df.index[-1]
    out = []
    for raw, c in zip(raws, conditions, strict=True):
        left = _num(operand_series(c.left, df).iloc[-1])
        right = _num(operand_series(c.right, df).iloc[-1])
        if left is None or right is None:
            return None
        out.append({"text": text_of(raw), "value": _shown(left) + (
                        f" vs {_shown(right)}" if c.right.kind == "indicator" else ""),
                    flag: bool(condition_mask(c, df).loc[d])})
    return out


def buy_checks(s: Session, symbol_id: int, strategy_ids: list[int],
               today: date) -> list[dict]:
    """The buy rules of each strategy against one stock, on the latest stored bar on or before
    `today`: {strategy_id, strategy, kind: "rule", conditions: [{text, value, met}], all_met},
    {.., kind: "no_data"} (no bar or a value is missing) or, for a day strategy,
    {.., kind: "rules_only", text} (its rules run on minute bars, no values here)."""
    df = get_frame(s, symbol_id, today)
    out: list[dict] = []
    for st in s.scalars(select(Strategy).where(Strategy.id.in_(strategy_ids))
                        .order_by(Strategy.id)):
        head = {"strategy_id": st.id, "strategy": st.name}
        if st.kind == "DAY":
            out.append({**head, "kind": "rules_only", "text": describe_day_strategy(st.definition)})
            continue
        sd = StrategyDef.model_validate(st.definition)
        conds = _condition_checks(df, st.definition["buy_all"], sd.buy_all,
                                  lambda c: describe_conditions([c]), "met")
        if conds is None:
            out.append({**head, "kind": "no_data"})
        else:
            out.append({**head, "kind": "rule", "conditions": conds,
                        "all_met": all(c["met"] for c in conds)})
    return out


def sell_checks(s: Session, account_id: int, today: date) -> dict[int, list[dict]]:
    """What the daily run checks for each OPEN position of the account, on the latest stored
    bar on or before `today`, by the rules of `generate_signals` (a position's own strategy,
    even paused; for an imported one every active long strategy assigned to the account).

    Items: {kind: "rule", strategy, conditions: [{text, value, triggered}]} (`value` is the
    left side now, a string); {kind: "no_data"} (a value is missing); {kind: "none"} (no
    strategy checks it); {kind: "pending"} (a sell or cover order is pending, the check
    skips it)."""
    positions = list(s.scalars(select(Position).where(
        Position.account_id == account_id, Position.status == "OPEN").order_by(Position.id)))
    pending = set(s.scalars(select(Order.position_id).where(
        Order.account_id == account_id, Order.status == "PENDING",
        Order.side.in_(CLOSING_SIDES), Order.position_id.is_not(None))))
    assigned = account_strategy_ids(s, account_id)
    active = {st.id: st for st in s.scalars(select(Strategy).where(
        Strategy.active.is_(True), Strategy.kind == "INVESTING", Strategy.id.in_(assigned)))}
    out: dict[int, list[dict]] = {}
    for pos in positions:
        if pos.id in pending:
            out[pos.id] = [{"kind": "pending"}]
            continue
        checking: list[Strategy] = []
        if pos.strategy_id is not None:
            owner = s.get(Strategy, pos.strategy_id)
            if owner is not None and owner.kind == "INVESTING":
                checking.append(owner)
        elif pos.source == "IMPORT" and pos.direction == "LONG":
            checking = [active[i] for i in sorted(active)
                        if StrategyDef.model_validate(active[i].definition).direction == "LONG"]
        if not checking:
            out[pos.id] = [{"kind": "none"}]
            continue
        df = get_frame(s, pos.symbol_id, today)
        items: list[dict] = []
        for st in checking:
            sd = StrategyDef.model_validate(st.definition)
            conds = _condition_checks(df, st.definition["sell_any"], sd.sell_any,
                                      describe_condition_is, "triggered")
            missing = conds is None
            if not missing:
                items.append({"kind": "rule", "strategy": st.name, "conditions": conds})
            elif {"kind": "no_data"} not in items:
                items.append({"kind": "no_data"})
        out[pos.id] = items
    return out


def visible_signals(s: Session, *, account_id: int, today: date,
                    replay_id: int | None = None) -> list[Signal]:
    """NEW signals this account can act on, strongest first. Live signals only, or with
    `replay_id` only that replay's (its BUYs skip the active and assigned checks: the replay
    runs the strategy as it was at the start).

    Entries (BUY, SHORT) need an active, assigned strategy, and one direction per stock: a
    SHORT is hidden beside an OPEN long or a PENDING BUY in the stock, a BUY beside an OPEN
    short or a PENDING SHORT. An exit (SELL, COVER) of a position the strategy opened needs
    nothing more (it closes what it opened, even once paused, archived or unassigned); a SELL
    of an imported position needs the strategy active and assigned.
    """
    assigned = account_strategy_ids(s, account_id)
    acted = select(SignalAction.signal_id).where(SignalAction.account_id == account_id)
    active = {st.id for st in s.scalars(select(Strategy).where(Strategy.active.is_(True)))}
    sigs = s.scalars(
        select(Signal)
        .where(Signal.status == "NEW", Signal.id.not_in(acted),
               Signal.replay_id.is_(None) if replay_id is None else Signal.replay_id == replay_id)
        .order_by(Signal.rank_score.desc(), Signal.id)
    )
    positions = {p.id: p for p in s.scalars(select(Position).where(
        Position.account_id == account_id))}
    held = {(p.strategy_id, p.symbol_id) for p in positions.values()
            if p.status == "OPEN" and p.source == "APP"}
    pending_sell_pos = set(s.scalars(select(Order.position_id).where(
        Order.account_id == account_id, Order.status == "PENDING",
        Order.side.in_(CLOSING_SIDES), Order.position_id.is_not(None))))
    pending = list(s.execute(select(Order.side, Order.symbol_id, Order.signal_id).where(
        Order.account_id == account_id, Order.status == "PENDING",
        Order.side.in_(OPENING_SIDES))))
    pending_buys = {sig_id for _, _, sig_id in pending if sig_id is not None}
    # side of an entry signal -> stocks where the other direction is open or pending
    blocked = {"BUY": {sym for side, sym, _ in pending if side == "SHORT"},
               "SHORT": {sym for side, sym, _ in pending if side == "BUY"}}
    for p in positions.values():
        if p.status == "OPEN":
            blocked["BUY" if p.direction == "SHORT" else "SHORT"].add(p.symbol_id)
    out = []
    for sig in sigs:
        if sig.side in CLOSING_SIDES:
            pos = positions.get(sig.position_id)
            if pos is None or pos.status != "OPEN" or pos.id in pending_sell_pos:
                continue
            if replay_id is None and pos.strategy_id != sig.strategy_id and not (
                    sig.strategy_id in active and sig.strategy_id in assigned):
                continue
        elif ((replay_id is None and (sig.strategy_id not in active
                                      or sig.strategy_id not in assigned))
              or (sig.strategy_id, sig.symbol_id) in held or sig.id in pending_buys
              or sig.symbol_id in blocked.get(sig.side, ())):
            continue
        out.append(sig)
    return out


def skip_signal(s: Session, signal_id: int, *, account_id: int) -> None:
    if s.get(SignalAction, (signal_id, account_id)) is None:
        s.add(SignalAction(signal_id=signal_id, account_id=account_id, status="SKIPPED"))
        s.flush()


@dataclass
class SignalView:
    signal: Signal
    sizing: Sizing | None
    cost_cad: Decimal | None
    fundable: bool
    # NO_ROOM when risk/concentration (or short cap) limits leave 0 shares, NO_CASH when cash
    # runs out, SHORTING_OFF_NOTE for a SHORT on an account with shorting off; None when
    # fundable or when it cannot be sized (no USD/CAD rate, invalid price).
    unfundable_reason: str | None = None


def fundable_flags(s: Session, signals: list[Signal], today: date, *,
                   account_id: int) -> list[SignalView]:
    """Walk NEW entries (BUY and SHORT) strongest first, spending a copy of the account's
    spendable cash less what pending limit orders reserve. A buy spends its cost, a short
    its margin; both the commission. Shorts are also held under the short cap."""
    settings = account_settings(s, account_id)
    fee = fx_fee_of(s, account_id)
    held_back = reserved(s, account_id=account_id)
    bal = {c: max(v - held_back.get(c, Decimal(0)), Decimal(0))
           for c, v in spendable(s, today, account_id=account_id).items()}
    fxr = fx_on_or_before(s, today)
    rate = fxr.rate if fxr is not None else None
    value = account_value(s, today, account_id=account_id)
    portfolio = value.total_cad
    # Room under the short cap (CAD), less the shorts funded in this pass; None: no cap.
    short_room = short_room_cad(value, settings.max_short_pct)
    commission = cash(settings.commission_per_trade)
    views: dict[int, SignalView] = {}
    # Planned loss and exposure (CAD) of the entries funded in this pass, per symbol.
    funded: dict[int, tuple[Decimal, Decimal]] = {}

    for i, sig in enumerate(signals):
        if not (sig.side in OPENING_SIDES and sig.status == "NEW"):
            views[i] = SignalView(sig, None, None, True)
        elif sig.side == "SHORT" and not settings.short_enabled:
            views[i] = SignalView(sig, None, None, False, SHORTING_OFF_NOTE)

    buys = sorted((i for i in range(len(signals)) if i not in views),
                  key=lambda i: -signals[i].rank_score)
    for i in buys:
        sig = signals[i]
        is_short = sig.side == "SHORT"
        sym = s.get(Symbol, sig.symbol_id)
        usd = sym.currency == "USD"
        if usd and rate is None:
            views[i] = SignalView(sig, None, None, False)
            continue
        fx_to_cad = rate if usd else Decimal(1)
        stop_pct = signal_stop_pct(s, sig)
        planned, exposure = exposure_for_symbol(s, sym.id, sig.close, fx_to_cad,
                                                account_id=account_id, stop_pct=stop_pct)
        extra_planned, extra_exposure = funded.get(sym.id, (Decimal(0), Decimal(0)))
        planned, exposure = planned + extra_planned, exposure + extra_exposure
        try:
            sizing = size_position(SizingInput(
                portfolio_value_cad=portfolio, risk_pct=settings.risk_pct,
                concentration_pct=settings.concentration_pct, stop_pct=stop_pct,
                price=sig.close, fx_to_cad=fx_to_cad,
                existing_planned_loss_cad=planned, existing_exposure_cad=exposure,
                direction=DIRECTION_OF[sig.side],
                short_room_cad=(max(short_room, Decimal(0))
                                if is_short and short_room is not None else None)))
        except ValueError:
            views[i] = SignalView(sig, None, None, False)
            continue
        n = sizing.shares
        if n <= 0:
            views[i] = SignalView(sig, sizing, None, False, NO_ROOM)
            continue
        if is_short:
            affordable = max_short_shares(sig.close, sym.currency, bal, rate or Decimal(1),
                                          fee, commission, settings.short_margin_pct)
        else:
            affordable = max_affordable_shares(sig.close, sym.currency, bal, rate or Decimal(1),
                                               fee, commission)
        if affordable < n:
            views[i] = SignalView(sig, sizing, None, False, NO_CASH)
            continue
        if is_short:
            need = short_margin(sig.close, n, settings.short_margin_pct) + commission
        else:
            need = cash(sig.close * n) + commission
        if not usd:
            bal["CAD"] -= need
            cost_cad = need
        else:
            from_usd = min(need, bal["USD"])
            shortfall = need - from_usd
            conv = cad_needed_for_usd(shortfall, rate, fee) if shortfall > 0 else Decimal(0)
            bal["USD"] -= from_usd
            bal["CAD"] -= conv
            cost_cad = cash(from_usd * rate) + conv
        views[i] = SignalView(sig, sizing, cost_cad, True)
        funded[sym.id] = (
            extra_planned + n * abs(sig.close - sizing.stop_price) * fx_to_cad,
            extra_exposure + n * sig.close * fx_to_cad)
        if is_short and short_room is not None:
            short_room -= n * sig.close * fx_to_cad
    return [views[i] for i in range(len(signals))]


def suggest(s: Session, *, account_id: int, symbol_id: int, price: Decimal,
            stop_price: Decimal | None, today: date,
            stop_pct: Decimal | None = None, direction: str = "LONG") -> Sizing:
    """Ticket suggestion and max for the account, from the stop typed (else `stop_pct`,
    else the account's `stop_pct`, or `short_stop_pct` for a short). A short is also held
    under the account's short cap."""
    settings = account_settings(s, account_id)
    if stop_pct is None:
        stop_pct = settings.short_stop_pct if direction == "SHORT" else settings.stop_pct
    sym = s.get(Symbol, symbol_id)
    fxr = fx_on_or_before(s, today)
    if sym.currency == "USD":
        if fxr is None:
            raise ValueError("no USD/CAD rate available")
        fx_to_cad = fxr.rate
    else:
        fx_to_cad = Decimal(1)
    planned, exposure = exposure_for_symbol(s, symbol_id, price, fx_to_cad,
                                            account_id=account_id, stop_pct=stop_pct)
    value = account_value(s, today, account_id=account_id)
    room = short_room_cad(value, settings.max_short_pct) if direction == "SHORT" else None
    return size_position(SizingInput(
        portfolio_value_cad=value.total_cad,
        risk_pct=settings.risk_pct, concentration_pct=settings.concentration_pct,
        stop_pct=stop_pct, price=price, fx_to_cad=fx_to_cad,
        existing_planned_loss_cad=planned, existing_exposure_cad=exposure,
        stop_price=stop_price, direction=direction,
        short_room_cad=None if room is None else max(room, Decimal(0))))
