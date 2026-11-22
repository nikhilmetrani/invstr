from decimal import Decimal

import pytest

from invstr.paper.wealthsimple import account_key, is_activities_csv, parse_activities, ref_of

HEAD = ("effective_date,effective_time,settlement_date,account_id,account_name,account_type,"
        "activity_type,activity_sub_type,description,direction,symbol,name,currency,quantity,"
        "unit_price,commission,net_cash_amount\n")


def row(*, acct="A1CAD", name="Non-registered", kind="Trade", sub="BUY", desc="", sym="",
        ccy="CAD", qty="", price="", comm="", net="", date="2026-11-19"):
    return (f'{date},10:00:00,,{acct},{name},{name},{kind},{sub},"{desc}",LONG,{sym},{sym} Inc,'
            f"{ccy},{qty},{price},{comm},{net}\n")


def buy(sym, qty, price, *, fx=None, net=None, **kw):
    desc = f"{sym} - X: Bought {qty} shares" + (f", FX Rate: {fx}" if fx else "")
    net = net if net is not None else str(-(Decimal(qty) * Decimal(price)).quantize(Decimal("0.01")))
    return row(sub="BUY", desc=desc, sym=sym, qty=qty, price=price, comm="0", net=net, **kw)


def money(amount, **kw):
    return row(kind="MoneyMovement", sub="EFT", desc="Deposit", qty=amount, net=amount, **kw)


def test_detects_the_activities_header():
    assert is_activities_csv(HEAD)
    assert is_activities_csv("﻿" + HEAD)
    assert not is_activities_csv("ticker,exchange,currency,shares,avg_cost\n")


def test_buys_become_holdings_and_cash_is_the_money_column():
    text = HEAD + money("100000") + buy("RY", "10", "150.00") + buy("RY", "10", "170.00")
    [a] = parse_activities(text)
    assert a.key == "A1" and a.label == "Non-registered (…A1)" and a.name == "Non-registered"
    [r] = a.rows
    assert (r.ticker, r.currency, r.shares, r.avg_cost) == ("RY", "CAD", Decimal(20), Decimal("160.0000"))
    assert a.cash == {"CAD": Decimal("96800.00"), "USD": Decimal("0.00")}


def test_fx_trades_are_usd_holdings_with_usd_average_cost():
    # Bought in CAD with an FX rate in the description: a USD-listed stock.
    text = HEAD + buy("NVDA", "100", "223.08479153", fx="1.4570", net="-22308.48")
    [a] = parse_activities(text)
    [r] = a.rows
    assert r.currency == "USD" and r.shares == 100
    assert r.avg_cost == Decimal("153.1124")  # 223.08479153 / 1.4570
    assert a.cash["CAD"] == Decimal("-22308.48")


def test_sells_reduce_shares_at_unchanged_average_and_zero_positions_drop():
    text = (HEAD + buy("RY", "10", "100") + buy("TD", "5", "80")
            + row(sub="SELL", desc="RY - Sold 4 shares", sym="RY", qty="-4", price="120", comm="0", net="480")
            + row(sub="SELL", desc="TD - Sold 5 shares", sym="TD", qty="5", price="90", comm="0", net="450"))
    [a] = parse_activities(text)
    [r] = a.rows
    assert (r.ticker, r.shares, r.avg_cost) == ("RY", Decimal(6), Decimal("100.0000"))


def test_more_sold_than_bought_is_reported_not_imported():
    text = HEAD + row(sub="SELL", desc="RY - Sold", sym="RY", qty="-3", price="100", comm="0", net="300")
    [a] = parse_activities(text)
    assert a.rows == []
    assert any("RY" in n and "earlier" in n for n in a.notes)


def test_accounts_are_kept_apart_and_other_activity_only_moves_cash():
    text = (HEAD + money("1000", acct="T9", name="TFSA") + buy("RY", "1", "100", acct="T9", name="TFSA")
            + row(kind="Dividend", sub="", desc="RY dividend", sym="RY", net="1.25", acct="T9", name="TFSA")
            + money("500", acct="U1USD", name="Non-registered", ccy="USD"))
    accts = parse_activities(text)
    assert [a.label for a in accts] == ["Non-registered (…U1)", "TFSA (…T9)"]
    usd, tfsa = accts
    assert usd.cash == {"CAD": Decimal("0.00"), "USD": Decimal("500.00")} and usd.rows == []
    assert tfsa.cash["CAD"] == Decimal("901.25")
    assert any("Dividend" in n for n in tfsa.notes)


def test_bad_numbers_name_the_line():
    with pytest.raises(ValueError, match="line 2"):
        parse_activities(HEAD + buy("RY", "ten", "100", net="-1"))


def test_cad_and_usd_sides_of_one_account_merge():
    text = (HEAD + money("1000", acct="H123CAD", name="TFSA")
            + money("200", acct="H123USD", name="TFSA", ccy="USD"))
    [a] = parse_activities(text)
    assert a.key == "H123" and ref_of(a.key) == "wealthsimple:H123"
    assert a.cash == {"CAD": Decimal("1000.00"), "USD": Decimal("200.00")}
    assert account_key("CAD") == "CAD"  # nothing left to strip: keep it


def test_suffixed_symbols_merge_with_plain_ones_as_canadian_listings():
    text = HEAD + buy("CNQ.TO", "10", "40") + buy("CNQ", "10", "50") + buy("rci-b.to", "2", "60")
    [a] = parse_activities(text)
    assert [(r.ticker, r.exchange, r.currency, r.shares, r.avg_cost) for r in a.rows] == [
        ("CNQ", "TSE", "CAD", Decimal(20), Decimal("45.0000")),
        ("RCI.B", "TSE", "CAD", Decimal(2), Decimal("60.0000"))]
