# ruff: noqa: RUF059
from datetime import date, timedelta

import pytest

from invstr.engine.signals import fundable_flags, generate_signals, universe
from invstr.models import Account, FxRate, Order, Signal, Watchlist, WatchlistItem
from invstr.money import D
from invstr.paper.cash import deposit
from invstr.strategy.rules import SEED_RSI_DEF
from tests.fakes import make_bars
from tests.paper.helpers import hold, load_bars, strategy, symbol

START = date(2026, 9, 1)


@pytest.fixture(autouse=True)
def account_one(s):
    s.add(Account(id=1, name="Paper account"))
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
    return st, sym, days


def test_buy_signal_when_rsi_below_30(s):
    st, sym, days = _setup(s)
    sigs = generate_signals(s, days[-1], late=False)
    assert len(sigs) == 1
    g = sigs[0]
    assert g.side == "BUY" and g.rank_score > 0 and g.indicator_value < 30
    assert g.close == D("61") and g.status == "NEW" and not g.late
    assert universe(s) == [sym]


def test_no_buy_if_strategy_already_holds(s):
    st, sym, days = _setup(s)
    hold(s, sym, 10, "61", strategy_id=st.id)
    assert generate_signals(s, days[-1], late=False) == []


def test_no_buy_if_pending_buy(s):
    st, sym, days = _setup(s)
    s.add(Order(account_id=1, shares=1, strategy_id=st.id, symbol_id=sym.id, side="BUY", fill_on=days[-1],
                status="PENDING"))
    s.flush()
    assert generate_signals(s, days[-1], late=False) == []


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
    assert not by[weaker.symbol_id].fundable
    # BBB (~222) cannot fit one share under the 10% cap of a 1500 account: limits, not cash.
    assert by[weaker.symbol_id].unfundable_reason == "no room under risk limits"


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
