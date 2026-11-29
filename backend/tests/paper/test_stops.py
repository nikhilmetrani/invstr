from sqlalchemy import select

from invstr.accounts import update_account
from invstr.models import CashEntry, Signal, Trade
from invstr.money import D
from invstr.paper.cash import balances, deposit
from invstr.paper.stops import process_stops
from tests.paper.helpers import FRI, MON, bar, fx_for, hold, load_bars, short, strategy, symbol


def _setup(s, mon_bar, currency="CAD"):
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA", currency)
    if currency == "USD":
        from invstr.fees import FxFee
        from invstr.paper.cash import convert

        convert(s, account_id=1, from_ccy="CAD", to_ccy="USD", amount=D("5000.00"),
                amount_is="to", rate=D("1.40"), fee=FxFee("PCT", D("1.5")), on=FRI)
    load_bars(s, sym, [bar(FRI, 50.0), mon_bar])
    pos = hold(s, sym, 100, "50")  # stop 45.0000
    return sym, pos


def test_stop_hit_fills_at_stop(s):
    _, pos = _setup(s, bar(MON, 47.0, low=44.0))
    cad_before = balances(s, account_id=1)["CAD"]

    [t] = process_stops(s, MON, account_id=1)

    assert (t.side, t.price, t.reason, t.shares, t.fill_date) == (
        "SELL", D("45.0000"), "STOP", 100, MON)
    assert t.realized_pnl == D("-500.00")
    assert (pos.status, pos.closed_on) == ("CLOSED", MON)
    assert balances(s, account_id=1)["CAD"] == cad_before + D("4500.00")
    sell = s.scalar(select(CashEntry).where(CashEntry.kind == "SELL"))
    assert sell.trade_id == t.id


def test_gap_down_fills_at_open(s):
    _, pos = _setup(s, bar(MON, 40.0, low=39.0))
    [t] = process_stops(s, MON, account_id=1)
    assert (t.price, t.reason) == (D("40.0000"), "STOP")
    assert pos.status == "CLOSED"


def test_stop_not_hit(s):
    _, pos = _setup(s, bar(MON, 47.0, low=45.01))
    assert process_stops(s, MON, account_id=1) == []
    assert pos.status == "OPEN"
    assert s.scalar(select(Trade)) is None


def test_no_bar_no_stop(s):
    _, pos = _setup(s, bar(FRI, 50.0))  # only Friday's bar
    assert process_stops(s, MON, account_id=1) == []
    assert pos.status == "OPEN"


def test_usd_stop_records_fx_and_keeps_proceeds_in_usd(s):
    _setup(s, bar(MON, 47.0, low=44.0), currency="USD")
    usd_before = balances(s, account_id=1)["USD"]

    update_account(s, 1, commission_per_trade=D("1"))
    [t] = process_stops(s, MON, fx_for(MON), account_id=1)

    assert (t.currency, t.fx_rate, t.commission, t.realized_pnl) == (
        "USD", D("1.40"), D("1.00"), D("-501.00"))
    assert balances(s, account_id=1)["USD"] == usd_before + D("4500.00") - D("1.00")


def test_position_opened_after_day_not_stopped(s):
    """Replaying an earlier day never stops out a position bought later."""
    deposit(s, D("100000"), FRI, account_id=1)
    sym = symbol(s, "AAA")
    load_bars(s, sym, [bar(FRI, 40.0, low=30.0), bar(MON, 50.0)])
    hold(s, sym, 100, "50", on=MON)  # stop 45, bought Monday
    assert process_stops(s, FRI, account_id=1) == []


def test_stop_out_supersedes_open_sell_signal(s):  # F3
    sym, pos = _setup(s, bar(MON, 47.0, low=44.0))
    st = strategy(s, "A")
    sig = Signal(run_date=FRI, strategy_id=st.id, symbol_id=sym.id, side="SELL",
                 close=D("50"), indicator_value=75.0, rank_score=0.0, status="NEW",
                 position_id=pos.id)
    s.add(sig)
    s.flush()

    process_stops(s, MON, account_id=1)

    assert sig.status == "SUPERSEDED"


def test_null_stop_never_sold(s):
    _, pos = _setup(s, bar(MON, 5.0, low=1.0))
    pos.stop_price = None  # e.g. an imported holding
    s.flush()
    assert process_stops(s, MON, account_id=1) == []
    assert pos.status == "OPEN"


def test_skip_symbols_left_alone(s):
    sym, pos = _setup(s, bar(MON, 47.0, low=44.0))
    assert process_stops(s, MON, account_id=1, skip_symbols={sym.id}) == []
    assert pos.status == "OPEN"


def _short_setup(s, mon_bar):
    deposit(s, D("1000"), FRI, account_id=1)
    sym = symbol(s, "SHT")
    load_bars(s, sym, [bar(FRI, 100.0), mon_bar])
    pos = short(s, sym, "10", "100", "1500.00", stop="110")
    return sym, pos


def test_short_stop_covers_at_stop(s):
    _, pos = _short_setup(s, bar(MON, 105.0, high=111.0))
    [t] = process_stops(s, MON, account_id=1)
    assert (t.side, t.price, t.reason, t.shares) == ("COVER", D("110.0000"), "STOP", D("10"))
    assert t.realized_pnl == D("-100.00")
    assert pos.status == "CLOSED"


def test_short_stop_not_hit_below_stop(s):
    _, pos = _short_setup(s, bar(MON, 105.0, high=109.99))
    assert process_stops(s, MON, account_id=1) == []
    assert pos.status == "OPEN"


def test_short_gap_up_covers_at_open(s):
    _, pos = _short_setup(s, bar(MON, 200.0))
    cad_before_short = D("1000.00")
    [t] = process_stops(s, MON, account_id=1)
    assert (t.side, t.price) == ("COVER", D("200.0000"))
    assert t.realized_pnl == D("-1000.00")
    assert pos.status == "CLOSED"
    assert balances(s, account_id=1)["CAD"] < cad_before_short
