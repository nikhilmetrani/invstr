"""Account limits on day-trading buys (spec 3.5): check_buy and the daily loss limit."""

from datetime import date
from decimal import Decimal

import pytest

from invstr.accounts import day_settings
from invstr.day.data import store_minutes
from invstr.day.limits import daily_loss
from invstr.day.orders import cancel_day_order, check_buy, place_bracket
from invstr.models import AccountSnapshot, CashEntry, FxRate
from tests.day.test_orders import MON, bought, bracket, day_account, mb, run, symbol, utc

TUE = date(2026, 11, 24)


def refused(s, acc, req, at):
    with pytest.raises(ValueError) as e:
        place_bracket(s, acc.id, req, at=at)
    return str(e.value)


def test_no_buys_after_1530(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    assert refused(s, acc, bracket(sym), utc("15:31")) == "no new buys after 15:30"
    assert place_bracket(s, acc.id, bracket(sym), at=utc("15:30")).status == "PENDING"
    # after the close it is an order for the next session, which starts at 09:30
    late = place_bracket(s, acc.id, bracket(sym), at=utc("17:00"))
    assert late.fill_after == utc("09:30", TUE)


def test_no_buys_after_uses_the_account_setting(s):
    acc = day_account(s, no_buys_after="11:00")
    sym = symbol(s, "SHOP")
    assert refused(s, acc, bracket(sym), utc("11:01")) == "no new buys after 11:00"


def test_max_trades_per_day_counts_filled_and_pending_buys(s):
    acc = day_account(s, max_open_positions=50)
    sym = symbol(s, "SHOP")
    bought(s, acc, sym, shares="1")  # filled
    cancelled = place_bracket(s, acc.id, bracket(sym, shares="1"), at=utc("10:02"))
    cancel_day_order(s, acc.id, cancelled.id, at=utc("10:02"))  # does not count
    for _ in range(8):
        place_bracket(s, acc.id, bracket(sym, shares="1"), at=utc("10:05"))
    place_bracket(s, acc.id, bracket(sym, shares="1"), at=utc("10:06"))  # the 10th
    assert refused(s, acc, bracket(sym, shares="1"), utc("10:07")) == (
        "max 10 trades a day reached")
    # an order placed after the close counts toward the next session
    assert place_bracket(s, acc.id, bracket(sym, shares="1"), at=utc("17:00")).fill_after == (
        utc("09:30", TUE))


def test_max_open_counts_open_positions_and_pending_buys(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")
    for i in range(3):
        bought(s, acc, sym, at=f"10:0{i * 2}", fill=f"10:0{i * 2 + 1}", shares="1")
    place_bracket(s, acc.id, bracket(sym, shares="1"), at=utc("10:10"))
    place_bracket(s, acc.id, bracket(sym, shares="1"), at=utc("10:10"))
    assert refused(s, acc, bracket(sym, shares="1"), utc("10:10")) == "5 open would be exceeded"


def test_max_size_per_position(s):
    acc = day_account(s)  # C$25,000, max 25% = C$6,250
    sym = symbol(s, "SHOP")  # last price 100
    # 70 x 100 x 1.0005 slippage = 7,003.50 = 28% of the account
    assert refused(s, acc, bracket(sym, shares="70"), utc("10:00")) == (
        "position would be 28% of the account (max 25%)")
    assert place_bracket(s, acc.id, bracket(sym, shares="62"), at=utc("10:00"))


def test_cash_only_cad(s):
    acc = day_account(s, max_position_pct=Decimal(100))
    sym = symbol(s, "SHOP")
    bought(s, acc, sym, shares="200")  # 20,010 paid, C$4,990 left; account still ~C$25,000
    assert refused(s, acc, bracket(sym, shares="60"), utc("10:05")) == (
        "not enough cash (need C$6,003, have C$4,990)")


def test_cash_only_usd(s):
    s.add(FxRate(date=MON, usd_cad=Decimal("1.40"), source="fake"))
    acc = day_account(s, cad=0, usd=10000, max_position_pct=Decimal(100))
    amd = symbol(s, "AMD", "USD")
    bought(s, acc, amd, shares="80")  # US$8,004 paid, US$1,996 left, no CAD to convert
    assert refused(s, acc, bracket(amd, shares="20"), utc("10:05")) == (
        "not enough cash (need US$2,001, have US$1,996)")


def test_usd_stock_without_any_rate(s):
    acc = day_account(s)
    amd = symbol(s, "AMD", "USD")
    assert refused(s, acc, bracket(amd), utc("10:00")) == "no USD/CAD rate yet"


def test_no_price_at_all(s):
    from tests.paper.helpers import symbol as bare_symbol

    acc = day_account(s)
    sym = bare_symbol(s, "NEWCO")
    assert refused(s, acc, bracket(sym), utc("10:00")) == "no price for NEWCO yet"


def test_estimate_uses_latest_intraday_close_over_the_daily_close(s):
    acc = day_account(s)
    sym = symbol(s, "SHOP")  # daily close 100
    store_minutes(s, sym.id, [mb("09:59", 120.0)], "yahoo")
    # 55 x 120.06 = 6,603 > 6,250; at the daily close it would be 5,503
    assert refused(s, acc, bracket(sym, shares="55"), utc("10:00")).startswith(
        "position would be 26%")


def test_daily_loss_reached_by_open_losses(s):
    acc = day_account(s, max_position_pct=Decimal(100))  # 2% of C$25,000 starting cash = C$500
    sym = symbol(s, "SHOP")
    bought(s, acc, sym, shares="200")  # at 100.05
    store_minutes(s, sym.id, [mb("10:30", 97.0)], "yahoo")  # open P&L -610
    loss = daily_loss(s, acc.id, day=MON, at=utc("10:31"), settings=day_settings(s, acc.id))
    assert (loss.pnl_cad, loss.limit_cad, loss.reached) == (
        Decimal("-610.00"), Decimal("500.00"), True)
    assert refused(s, acc, bracket(sym, shares="1"), utc("10:31")) == (
        "daily loss limit reached (C$610 of C$500)")


def test_daily_loss_counts_realized_losses_today(s):
    acc = day_account(s, max_position_pct=Decimal(100))
    sym = symbol(s, "SHOP")
    pos = bought(s, acc, sym, shares="200")
    run(s, acc, sym, mb("10:02", 97.0))  # stop at 99.0495 -> gap fill at 97 x 0.9995
    assert pos.status == "CLOSED"
    loss = daily_loss(s, acc.id, day=MON, at=utc("10:03"), settings=day_settings(s, acc.id))
    assert loss.reached and loss.pnl_cad < Decimal(-600)
    # the next session starts afresh: yesterday's realized loss does not count
    tue = daily_loss(s, acc.id, day=TUE, at=utc("09:30", TUE), settings=day_settings(s, acc.id))
    assert tue.pnl_cad == 0 and not tue.reached


def test_daily_loss_pct_base_is_the_previous_snapshot(s):
    acc = day_account(s, max_position_pct=Decimal(100))
    sym = symbol(s, "SHOP")
    bought(s, acc, sym, shares="200")
    store_minutes(s, sym.id, [mb("10:30", 97.0)], "yahoo")
    s.add(AccountSnapshot(account_id=acc.id, date=date(2026, 11, 20), total_cad=Decimal(40000),
                          net_deposits_cad=Decimal(40000), usd_cad=Decimal("1.4")))
    s.flush()
    loss = daily_loss(s, acc.id, day=MON, at=utc("10:31"), settings=day_settings(s, acc.id))
    assert loss.limit_cad == Decimal("800.00") and not loss.reached
    assert place_bracket(s, acc.id, bracket(sym, shares="1"), at=utc("10:31"))


def test_daily_loss_cad_amount(s):
    acc = day_account(s, max_daily_loss_kind="CAD", max_daily_loss_value=Decimal(1000),
                      max_position_pct=Decimal(100))
    sym = symbol(s, "SHOP")
    bought(s, acc, sym, shares="200")
    store_minutes(s, sym.id, [mb("10:30", 97.0)], "yahoo")
    loss = daily_loss(s, acc.id, day=MON, at=utc("10:31"), settings=day_settings(s, acc.id))
    assert loss.limit_cad == Decimal("1000.00") and not loss.reached


def test_checks_run_in_order(s):
    """The first failing check wins: time, FX rate, daily loss, trades, open, size, cash.
    Each step breaks every later limit too, then lifts its own."""
    from invstr.accounts import update_day_settings

    acc = day_account(s, max_position_pct=Decimal(100))
    sym = symbol(s, "SHOP")
    bought(s, acc, sym, shares="200")  # C$4,990 cash left; account ~C$25,000
    store_minutes(s, sym.id, [mb("10:30", 97.0)], "yahoo")  # open P&L -610 (limit 500)
    s.add(CashEntry(account_id=acc.id, date=MON, currency="USD", amount=Decimal(1),
                    kind="DEPOSIT"))  # USD held, no rate yet
    s.flush()
    update_day_settings(s, acc.id, today=MON, max_trades_per_day=1, max_open_positions=1,
                        max_position_pct=Decimal(20))

    def check(hhmm="10:31", est=Decimal(6000)):
        return check_buy(s, acc.id, at=utc(hhmm), symbol_id=sym.id, est_cost_cad=est,
                         settings=day_settings(s, acc.id))

    assert check("15:45") == "no new buys after 15:30"
    assert check() == "no USD/CAD rate yet"
    s.add(FxRate(date=MON, usd_cad=Decimal("1.40"), source="fake"))
    s.flush()
    assert check() == "daily loss limit reached (C$610 of C$500)"
    update_day_settings(s, acc.id, today=MON, max_daily_loss_kind="CAD",
                        max_daily_loss_value=Decimal(5000))
    assert check() == "max 1 trades a day reached"
    update_day_settings(s, acc.id, today=MON, max_trades_per_day=10)
    assert check() == "1 open would be exceeded"
    update_day_settings(s, acc.id, today=MON, max_open_positions=5)
    assert check() == "position would be 24% of the account (max 20%)"
    update_day_settings(s, acc.id, today=MON, max_position_pct=Decimal(25))
    assert check() == "not enough cash (need C$6,000, have C$4,990)"
    assert check(est=Decimal(1000)) is None


def test_usd_deposit_older_than_any_rate_refuses_with_plain_reason(s):
    acc = day_account(s, usd=1000)  # USD deposited on MON
    s.add(FxRate(date=TUE, usd_cad=Decimal("1.40"), source="fake"))  # only a later rate
    sym = symbol(s, "SHOP")
    assert refused(s, acc, bracket(sym, shares="1"), utc("10:00", TUE)) == "no USD/CAD rate yet"
