from datetime import date
from decimal import Decimal as D

from invstr.models import Trade
from invstr.paper.metrics import cumulative_returns, max_drawdown, trade_stats

DAY = date(2026, 11, 20)


def sell(pnl, shares="10", avg="100", fx="1"):
    return Trade(side="SELL", shares=D(shares), price=D(100), currency="CAD", fill_date=DAY,
                 reason="SIGNAL", realized_pnl=D(pnl), fx_rate=D(fx),
                 avg_cost=None if avg is None else D(avg))


def test_win_and_loss():
    st = trade_stats([sell("100"), sell("-50"),
                      Trade(side="BUY", shares=D(1), price=D(1), currency="CAD",
                            fill_date=DAY, reason="SIGNAL")])
    assert (st.closed, st.win_rate, st.avg_gain_pct, st.avg_loss_pct) == (
        2, D("50.00"), D("10.00"), D("-5.00"))
    assert st.realized_cad == D(50)


def test_usd_converted_and_missing_avg_cost():
    st = trade_stats([sell("10", fx="1.4"), sell("20", avg=None)])
    assert st.realized_cad == D("14.0") + D(20)
    assert st.closed == 2 and st.avg_gain_pct == D("1.00")


def test_empty():
    st = trade_stats([])
    assert (st.closed, st.win_rate, st.avg_gain_pct, st.realized_cad) == (0, None, None, 0)


def pts(*vals):
    return [(date(2026, 11, 1 + i), D(t), D(n)) for i, (t, n) in enumerate(vals)]


def test_cumulative_and_drawdown():
    r = cumulative_returns(pts((100, 100), (110, 100), (99, 100)))
    assert [x for _, x in r] == [D(0), D(10), D(-1)]
    assert max_drawdown(r) == D("-10.00")
    assert max_drawdown([]) == 0


def test_deposit_does_not_move_return():
    r = cumulative_returns(pts((100, 100), (100, 100), (200, 200), (220, 200)))
    assert [round(x, 6) for _, x in r] == [0, 0, 0, 10]
