# ruff: noqa: RUF059
from datetime import date, timedelta

import pytest

from invstr.day.library import DAY_LIBRARY
from invstr.engine.signals import (
    buy_checks,
    fundable_flags,
    generate_signals,
    sell_checks,
    skip_signal,
    suggest,
    universe,
    visible_signals,
)
from invstr.models import (
    Account,
    AccountStrategy,
    FxRate,
    Order,
    Signal,
    Watchlist,
    WatchlistItem,
)
from invstr.money import D
from invstr.paper.cash import deposit
from invstr.strategy.rules import SEED_RSI_DEF
from tests.fakes import make_bars
from tests.paper.helpers import hold, load_bars, strategy, symbol

START = date(2026, 9, 1)


@pytest.fixture(autouse=True)
def account_one(s):
    s.add(Account(id=1, name="Paper account", watchlists_all=True))
    s.flush()


def assign(s, account_id, st):
    s.merge(AccountStrategy(account_id=account_id, strategy_id=st.id))
    s.flush()


def _days(closes):
    bars = make_bars(START, closes)
    return bars, [b.date for b in bars]


FALL = [100 - i for i in range(40)]
RISE = [50 + i for i in range(40)]
_NOISY_FALL = [300.0]
for _i in range(39):
    _NOISY_FALL.append(_NOISY_FALL[-1] + (1 if _i % 4 == 3 else -3))


def _setup(s, closes=FALL, ticker="AAA", ccy="CAD", active=True):
    st = strategy(s, f"rsi-{ticker}-{s.query(Signal).count()}-{id(closes)}")
    st.definition = SEED_RSI_DEF
    st.active = active
    sym = symbol(s, ticker, ccy)
    wl = s.query(Watchlist).first()
    if wl is None:
        wl = Watchlist(name="wl")
        s.add(wl)
        s.flush()
    s.add(WatchlistItem(watchlist_id=wl.id, symbol_id=sym.id))
    bars, days = _days(closes)
    load_bars(s, sym, bars)
    s.flush()
    assign(s, 1, st)  # unassigned strategies generate no buys
    return st, sym, days


def test_buy_signal_when_rsi_below_30(s):
    st, sym, days = _setup(s)
    sigs = generate_signals(s, days[-1], late=False)
    assert len(sigs) == 1
    g = sigs[0]
    assert g.side == "BUY" and g.rank_score > 0 and g.indicator_value < 30
    assert g.close == D("61") and g.status == "NEW" and not g.late
    assert universe(s) == [sym]


def test_buy_hidden_where_strategy_already_holds(s):
    st, sym, days = _setup(s)
    assign(s, 1, st)
    hold(s, sym, 10, "61", strategy_id=st.id)
    assert len(generate_signals(s, days[-1], late=False)) == 1
    assert visible_signals(s, account_id=1, today=days[-1]) == []


def test_buy_hidden_if_pending_buy_for_signal(s):
    st, sym, days = _setup(s)
    assign(s, 1, st)
    [sig] = generate_signals(s, days[-1], late=False)
    assert visible_signals(s, account_id=1, today=days[-1]) == [sig]
    s.add(Order(account_id=1, shares=1, strategy_id=st.id, symbol_id=sym.id, side="BUY",
                fill_on=days[-1], status="PENDING", signal_id=sig.id))
    s.flush()
    assert visible_signals(s, account_id=1, today=days[-1]) == []


def test_sell_only_for_owning_strategy(s):
    st, sym, days = _setup(s, RISE)
    manual = hold(s, sym, 10, "60")
    assert generate_signals(s, days[-1], late=False) == []
    owned = hold(s, sym, 5, "60", strategy_id=st.id)
    sigs = generate_signals(s, days[-1], late=False)
    assert len(sigs) == 1
    assert sigs[0].side == "SELL" and sigs[0].position_id == owned.id
    assert sigs[0].rank_score == 0 and manual.id != owned.id


def test_no_sell_if_pending_sell(s):
    st, sym, days = _setup(s, RISE)
    pos = hold(s, sym, 5, "60", strategy_id=st.id)
    s.add(Order(account_id=1, shares=5, strategy_id=st.id, symbol_id=sym.id, side="SELL", position_id=pos.id,
                fill_on=days[-1], status="PENDING"))
    s.flush()
    assert generate_signals(s, days[-1], late=False) == []


def test_rerun_same_day_no_duplicates(s):
    st, sym, days = _setup(s)
    generate_signals(s, days[-1], late=False)
    generate_signals(s, days[-1], late=False)
    assert s.query(Signal).count() == 1


def test_rerun_keeps_acted_status(s):
    st, sym, days = _setup(s)
    g = generate_signals(s, days[-1], late=False)[0]
    g.status = "ACTED"
    s.flush()
    again = generate_signals(s, days[-1], late=False)
    assert again[0].id == g.id and again[0].status == "ACTED"


def test_newer_signal_supersedes_older(s):
    st, sym, days = _setup(s)
    first = generate_signals(s, days[-2], late=False)[0]
    generate_signals(s, days[-1], late=False)
    s.refresh(first)
    assert first.status == "SUPERSEDED"
    assert s.query(Signal).filter_by(status="NEW").count() == 1


def test_older_signal_kept_if_not_replaced(s):
    st, sym, days = _setup(s, FALL[:35] + [FALL[34] + 20 * (i + 1) for i in range(5)])
    day1 = days[34]
    first = generate_signals(s, day1, late=False)[0]
    assert generate_signals(s, days[-1], late=False) == []
    s.refresh(first)
    assert first.status == "NEW"


def test_late_flag_set(s):
    st, sym, days = _setup(s)
    assert generate_signals(s, days[-1], late=True)[0].late is True


def test_inactive_strategy_ignored(s):
    _setup(s, active=False)
    assert generate_signals(s, START + timedelta(days=60), late=False) == []


def test_short_history_no_signal(s):
    st, sym, days = _setup(s, FALL[:5])
    assert generate_signals(s, days[-1], late=False) == []


def test_fundable_flags_rank_order(s):
    st, a, days = _setup(s, FALL, "AAA")
    st2, b, _ = _setup(s, _NOISY_FALL, "BBB")
    st2.active = False
    s.flush()
    st.active = True
    # one strategy, two watchlist symbols
    today = days[-1]
    sigs = generate_signals(s, today, late=False)
    assert len(sigs) == 2
    deposit(s, D("1500"), today, account_id=1)
    views = fundable_flags(s, sigs, today, account_id=1)
    by = {v.signal.symbol_id: v for v in views}
    stronger = max(sigs, key=lambda g: g.rank_score)
    weaker = min(sigs, key=lambda g: g.rank_score)
    assert stronger.rank_score > weaker.rank_score
    assert by[stronger.symbol_id].fundable and by[stronger.symbol_id].cost_cad > 0
    assert by[stronger.symbol_id].unfundable_reason is None
    # BBB (~222) cannot fit one whole share under the 10% cap of a 1500 account: sized rules
    # buy whole shares only, so it gets none and is not fundable.
    weak = by[weaker.symbol_id]
    assert not weak.fundable and weak.sizing.shares == 0 and weak.unfundable_reason


def test_unfundable_for_cash_says_so(s):  # M7
    st, sym, days = _setup(s, FALL)
    today = days[-1]
    [sig] = generate_signals(s, today, late=False)
    deposit(s, D("100000"), today, account_id=1)
    other = symbol(s, "BIG", "CAD")
    load_bars(s, other, make_bars(START, [100.0] * 40))
    hold(s, other, 990, "100", on=today)  # 1000 CAD cash left
    v = fundable_flags(s, [sig], today, account_id=1)[0]
    assert not v.fundable and v.sizing.shares > 0
    assert v.unfundable_reason == "not enough cash"


def test_unfundable_for_risk_limits_says_so(s):  # M7
    st, sym, days = _setup(s, FALL)
    today = days[-1]
    [sig] = generate_signals(s, today, late=False)
    deposit(s, D("100000"), today, account_id=1)
    # An existing position (another strategy) already uses the symbol's whole cap.
    hold(s, sym, 10000, "60", on=today)
    deposit(s, D("600000"), today, account_id=1)
    v = fundable_flags(s, [sig], today, account_id=1)[0]
    assert not v.fundable and v.sizing is not None and v.sizing.shares == 0
    assert v.unfundable_reason == "no room under risk limits"


def test_fundable_usd_includes_fx_charge(s):
    st, sym, days = _setup(s, FALL, "UUU", "USD")
    today = days[-1]
    s.add(FxRate(date=today, usd_cad=D("1.40"), source="fake"))
    deposit(s, D("100000"), today, account_id=1)
    sig = generate_signals(s, today, late=False)[0]
    v = fundable_flags(s, [sig], today, account_id=1)[0]
    assert v.fundable
    assert v.cost_cad == (sig.close * v.sizing.shares * D("1.40") * D("1.015")).quantize(D("0.01"))


def test_sells_always_fundable(s):
    st, sym, days = _setup(s, RISE)
    hold(s, sym, 5, "60", strategy_id=st.id)
    sig = generate_signals(s, days[-1], late=False)[0]
    v = fundable_flags(s, [sig], days[-1], account_id=1)[0]
    assert v.fundable and v.sizing is None


def test_buy_signal_visible_only_in_accounts_running_strategy(s):
    s.add(Account(id=2, name="Other", watchlists_all=True))
    st, sym, days = _setup(s)
    assign(s, 1, st)
    [sig] = generate_signals(s, days[-1], late=False)
    assert visible_signals(s, account_id=1, today=days[-1]) == [sig]
    assert visible_signals(s, account_id=2, today=days[-1]) == []


def test_skip_in_one_account_keeps_signal_in_other(s):
    s.add(Account(id=2, name="Other", watchlists_all=True))
    st, sym, days = _setup(s)
    assign(s, 1, st)
    assign(s, 2, st)
    [sig] = generate_signals(s, days[-1], late=False)
    skip_signal(s, sig.id, account_id=1)
    assert visible_signals(s, account_id=1, today=days[-1]) == []
    assert visible_signals(s, account_id=2, today=days[-1]) == [sig]


def _imported(s, sym, account_id, shares=5):
    pos = hold(s, sym, shares, "60", account_id=account_id)
    pos.source = "IMPORT"
    pos.stop_price = None
    s.flush()
    return pos


def test_imported_position_gets_sell_signal_from_each_assigned_strategy(s):
    st, sym, days = _setup(s, RISE)
    st2 = strategy(s, "second")
    st2.definition = SEED_RSI_DEF
    assign(s, 1, st)
    assign(s, 1, st2)
    pos = _imported(s, sym, 1)
    sigs = generate_signals(s, days[-1], late=False)
    sells = [g for g in sigs if g.side == "SELL"]
    assert {g.strategy_id for g in sells} == {st.id, st2.id}
    assert all(g.position_id == pos.id for g in sells)
    assert len(visible_signals(s, account_id=1, today=days[-1])) == 2


def test_imported_sell_signals_isolated_per_account(s):
    s.add(Account(id=2, name="Other", watchlists_all=True))
    s.flush()
    st, sym, days = _setup(s, RISE)
    assign(s, 1, st)
    assign(s, 2, st)
    p1 = _imported(s, sym, 1)
    p2 = _imported(s, sym, 2)
    generate_signals(s, days[-1], late=False)
    assert s.query(Signal).filter_by(side="SELL").count() == 2
    v1 = visible_signals(s, account_id=1, today=days[-1])
    v2 = visible_signals(s, account_id=2, today=days[-1])
    assert [g.position_id for g in v1] == [p1.id]
    assert [g.position_id for g in v2] == [p2.id]


def test_imported_position_of_unassigned_strategy_gets_no_sell(s):
    st, sym, days = _setup(s, RISE)
    s.query(AccountStrategy).filter_by(strategy_id=st.id).delete()  # _setup assigns it
    _imported(s, sym, 1)
    assert generate_signals(s, days[-1], late=False) == []


def test_fundable_flags_respect_reserved_cash(s):
    st, sym, days = _setup(s, FALL)
    today = days[-1]
    deposit(s, D("100000"), today, account_id=1)
    [sig] = generate_signals(s, today, late=False)
    assert fundable_flags(s, [sig], today, account_id=1)[0].fundable
    other = symbol(s, "OTH", "CAD")
    s.add(Order(account_id=1, shares=1000, strategy_id=None, symbol_id=other.id, side="BUY",
                order_type="LIMIT", limit_price=D("99"), fill_on=today, status="PENDING"))
    s.flush()
    v = fundable_flags(s, [sig], today, account_id=1)[0]
    assert not v.fundable and v.unfundable_reason == "not enough cash"


def test_suggest_uses_typed_stop(s):
    st, sym, days = _setup(s, FALL)
    today = days[-1]
    a = s.get(Account, 1)
    a.risk_pct = D("1")
    a.concentration_pct = D("100")
    deposit(s, D("100000"), today, account_id=1)
    z = suggest(s, account_id=1, symbol_id=sym.id, price=D("100"), stop_price=D("95"),
                today=today)
    assert z.by_risk == 200 and z.stop_price == D("95")
    z2 = suggest(s, account_id=1, symbol_id=sym.id, price=D("100"), stop_price=None, today=today)
    assert z2.stop_price == D("100") * (1 - a.stop_pct / 100)


def test_owned_position_sell_visible_after_strategy_unassigned(s):
    st, sym, days = _setup(s, RISE)
    assign(s, 1, st)
    pos = hold(s, sym, 5, "60", strategy_id=st.id)
    [sig] = generate_signals(s, days[-1], late=False)
    s.query(AccountStrategy).delete()
    s.flush()
    assert visible_signals(s, account_id=1, today=days[-1]) == [sig]
    assert sig.position_id == pos.id


def test_imported_sell_hidden_when_strategy_unassigned_after_generation(s):
    st, sym, days = _setup(s, RISE)
    assign(s, 1, st)
    _imported(s, sym, 1)
    generate_signals(s, days[-1], late=False)
    assert len(visible_signals(s, account_id=1, today=days[-1])) == 1
    s.query(AccountStrategy).delete()
    s.flush()
    assert visible_signals(s, account_id=1, today=days[-1]) == []


def test_sell_hidden_when_position_closed_or_sell_pending(s):
    st, sym, days = _setup(s, RISE)
    assign(s, 1, st)
    pos = hold(s, sym, 5, "60", strategy_id=st.id)
    [sig] = generate_signals(s, days[-1], late=False)
    s.add(Order(account_id=1, shares=5, strategy_id=st.id, symbol_id=sym.id, side="SELL",
                position_id=pos.id, fill_on=days[-1], status="PENDING"))
    s.flush()
    assert visible_signals(s, account_id=1, today=days[-1]) == []
    s.query(Order).delete()
    pos.status = "CLOSED"
    s.flush()
    assert visible_signals(s, account_id=1, today=days[-1]) == []
    assert sig.status == "NEW"


# --- sell_check: what the daily run checks for each holding ---

def test_sell_check_imported_holding_shows_rule_and_value(s):
    st, sym, days = _setup(s, RISE)
    pos = _imported(s, sym, 1)
    out = sell_checks(s, 1, days[-1])[pos.id]
    assert out[0]["kind"] == "rule" and out[0]["strategy"] == st.name
    cond = out[0]["conditions"][0]
    assert cond["text"] == "RSI 14 is above 70"
    assert float(cond["value"]) > 70 and cond["triggered"] is True


def test_sell_check_not_triggered_value_is_string(s):
    st, sym, days = _setup(s, FALL)
    pos = _imported(s, sym, 1)
    cond = sell_checks(s, 1, days[-1])[pos.id][0]["conditions"][0]
    assert cond["triggered"] is False and isinstance(cond["value"], str)


def test_sell_check_no_data_when_indicator_missing(s):
    st, sym, days = _setup(s, [50, 51, 52, 53, 54])
    pos = _imported(s, sym, 1)
    assert sell_checks(s, 1, days[-1])[pos.id] == [{"kind": "no_data"}]


def test_sell_check_none_without_assigned_active_strategy(s):
    st, sym, days = _setup(s, RISE)
    st.active = False
    pos = _imported(s, sym, 1)
    assert sell_checks(s, 1, days[-1])[pos.id] == [{"kind": "none"}]


def test_sell_check_pending_sell_order(s):
    st, sym, days = _setup(s, RISE)
    pos = _imported(s, sym, 1)
    s.add(Order(account_id=1, symbol_id=sym.id, side="SELL", shares=5, status="PENDING",
                position_id=pos.id, fill_on=days[-1]))
    s.flush()
    assert sell_checks(s, 1, days[-1])[pos.id] == [{"kind": "pending"}]


def test_sell_check_owned_position_uses_its_strategy_even_if_paused(s):
    st, sym, days = _setup(s, RISE)
    st.active = False
    pos = hold(s, sym, 5, "60", strategy_id=st.id)
    out = sell_checks(s, 1, days[-1])[pos.id]
    assert out[0]["kind"] == "rule" and out[0]["strategy"] == st.name


def test_sell_check_day_strategy_owner_is_not_a_checker(s):
    st, sym, days = _setup(s, RISE)
    st.kind = "DAY"
    pos = hold(s, sym, 5, "60", strategy_id=st.id)
    assert sell_checks(s, 1, days[-1])[pos.id] == [{"kind": "none"}]


def test_sell_check_indicator_right_side_shows_both_values(s):
    st, sym, days = _setup(s, RISE)
    st.definition = {**SEED_RSI_DEF, "sell_any": [{
        "left": {"kind": "indicator", "indicator": "close"}, "op": "below",
        "right": {"kind": "indicator", "indicator": "sma", "params": {"period": 5}}}]}
    pos = _imported(s, sym, 1)
    cond = sell_checks(s, 1, days[-1])[pos.id][0]["conditions"][0]
    assert cond["text"] == "Close is below SMA 5"
    assert " vs " in cond["value"] and cond["triggered"] is False


# --- buy_checks: the buy rules against one stock ---

MIXED = [100, 98, 99, 97, 98, 96, 97, 95, 96, 94, 97, 96, 99, 98, 100, 99, 101, 100]


def test_buy_checks_values(s):
    st, sym, days = _setup(s, MIXED)
    [item] = buy_checks(s, sym.id, [st.id], days[-1])
    cond = item["conditions"][0]
    assert item["kind"] == "rule" and item["strategy"] == st.name
    assert item["strategy_id"] == st.id
    assert cond["text"] == "RSI 14 < 30"
    assert 30 < float(cond["value"]) < 100 and isinstance(cond["value"], str)
    assert cond["met"] is False and item["all_met"] is False


def test_buy_checks_all_met(s):
    st, sym, days = _setup(s, FALL)
    [item] = buy_checks(s, sym.id, [st.id], days[-1])
    assert item["conditions"][0]["met"] is True and item["all_met"] is True


def test_buy_checks_no_data(s):
    st, sym, days = _setup(s, [50, 51, 52, 53, 54])
    [item] = buy_checks(s, sym.id, [st.id], days[-1])
    assert item == {"strategy_id": st.id, "strategy": st.name, "kind": "no_data"}
    assert buy_checks(s, sym.id, [st.id], date(2020, 1, 1))[0]["kind"] == "no_data"


def test_buy_checks_day_strategy_rules_only(s):
    st, sym, days = _setup(s, FALL)
    st.kind = "DAY"
    st.definition = DAY_LIBRARY[0][1]
    s.flush()
    [item] = buy_checks(s, sym.id, [st.id], days[-1])
    assert item["kind"] == "rules_only" and "Buy when" in item["text"]
    assert "conditions" not in item
