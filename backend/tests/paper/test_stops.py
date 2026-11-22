from sqlalchemy import select

from invstr.app_settings import AppSettings
from invstr.models import CashEntry, Signal, Trade
from invstr.money import D
from invstr.paper.cash import balances, deposit
from invstr.paper.stops import process_stops
from tests.paper.helpers import FRI, MON, bar, fx_for, hold, load_bars, strategy, symbol

SETTINGS = AppSettings()


def _setup(s, mon_bar, currency="CAD"):
    deposit(s, D("100000"), FRI)
    sym = symbol(s, "AAA", currency)
    if currency == "USD":
        from invstr.paper.cash import convert

        convert(s, from_ccy="CAD", to_ccy="USD", amount=D("5000.00"), amount_is="to",
                rate=D("1.40"), charge_pct=D("1.5"), on=FRI)
    load_bars(s, sym, [bar(FRI, 50.0), mon_bar])
    pos = hold(s, sym, 100, "50")  # stop 45.0000
    return sym, pos


def test_stop_hit_fills_at_stop(s):
    _, pos = _setup(s, bar(MON, 47.0, low=44.0))
    cad_before = balances(s)["CAD"]

    [t] = process_stops(s, MON, SETTINGS)

    assert (t.side, t.price, t.reason, t.shares, t.fill_date) == (
        "SELL", D("45.0000"), "STOP", 100, MON)
    assert t.realized_pnl == D("-500.00")
    assert (pos.status, pos.closed_on) == ("CLOSED", MON)
    assert balances(s)["CAD"] == cad_before + D("4500.00")
    sell = s.scalar(select(CashEntry).where(CashEntry.kind == "SELL"))
    assert sell.trade_id == t.id


def test_gap_down_fills_at_open(s):
    _, pos = _setup(s, bar(MON, 40.0, low=39.0))
    [t] = process_stops(s, MON, SETTINGS)
    assert (t.price, t.reason) == (D("40.0000"), "STOP")
    assert pos.status == "CLOSED"


def test_stop_not_hit(s):
    _, pos = _setup(s, bar(MON, 47.0, low=45.01))
    assert process_stops(s, MON, SETTINGS) == []
    assert pos.status == "OPEN"
    assert s.scalar(select(Trade)) is None


def test_no_bar_no_stop(s):
    _, pos = _setup(s, bar(FRI, 50.0))  # only Friday's bar
    assert process_stops(s, MON, SETTINGS) == []
    assert pos.status == "OPEN"


def test_usd_stop_records_fx_and_keeps_proceeds_in_usd(s):
    _setup(s, bar(MON, 47.0, low=44.0), currency="USD")
    usd_before = balances(s)["USD"]

    [t] = process_stops(s, MON, AppSettings(commission_per_trade=D("1")), fx=fx_for(MON))

    assert (t.currency, t.fx_rate, t.commission, t.realized_pnl) == (
        "USD", D("1.40"), D("1.00"), D("-501.00"))
    assert balances(s)["USD"] == usd_before + D("4500.00") - D("1.00")


def test_position_opened_after_day_not_stopped(s):
    """Replaying an earlier day never stops out a position bought later."""
    deposit(s, D("100000"), FRI)
    sym = symbol(s, "AAA")
    load_bars(s, sym, [bar(FRI, 40.0, low=30.0), bar(MON, 50.0)])
    hold(s, sym, 100, "50", on=MON)  # stop 45, bought Monday
    assert process_stops(s, FRI, SETTINGS) == []


def test_stop_out_supersedes_open_sell_signal(s):  # F3
    sym, pos = _setup(s, bar(MON, 47.0, low=44.0))
    st = strategy(s, "A")
    sig = Signal(run_date=FRI, strategy_id=st.id, symbol_id=sym.id, side="SELL",
                 close=D("50"), indicator_value=75.0, rank_score=0.0, status="NEW",
                 position_id=pos.id)
    s.add(sig)
    s.flush()

    process_stops(s, MON, SETTINGS)

    assert sig.status == "SUPERSEDED"
