
import pytest
from sqlalchemy import select

from invstr.models import AccountFlow, CashEntry, FxRate, Order, Position
from invstr.money import D
from invstr.paper.cash import balances, net_deposits_cad
from invstr.paper.imports import (
    ImportRow,
    ShortsOpen,
    import_snapshot,
    normalize_listing,
    parse_template_csv,
    preview,
)
from invstr.paper.valuation import account_value, snapshot, twr
from tests.paper.helpers import FRI, MON, bar, fx_for, load_bars, short, symbol

CSV = "ticker,exchange,currency,shares,avg_cost\nAAA,TSE,CAD,12.5,10\nUUU,NASDAQ,USD,5,20\n"


def row(t="AAA", ccy="CAD", shares="10", cost="10") -> ImportRow:
    return ImportRow(t, "", ccy, D(shares), D(cost))


def test_template_csv_parses_and_rejects_bad_header():
    rows = parse_template_csv(CSV)
    assert [(r.ticker, r.shares) for r in rows] == [("AAA", D("12.5")), ("UUU", D("5"))]
    shuffled = "AVG_COST,Shares,currency,exchange,Ticker\n10,3,cad,TSE,aaa\n"
    assert parse_template_csv(shuffled)[0] == ImportRow("AAA", "TSE", "CAD", D("3"), D("10"))
    with pytest.raises(ValueError, match="CSV header must be"):
        parse_template_csv("ticker,shares\nA,1\n")


def test_preview_floors_fractional_and_flags_unmatched(s):
    symbol(s, "AAA")
    rows = [row("AAA", shares="12.123456"), row("AAA", shares="0.00001"), row("NOPE"),
            row("AAA", ccy="EUR"), row("AAA", cost="0"), row("AAA", shares="0.4")]
    out = preview(s, rows)
    assert [p.status for p in out] == ["FLOORED", "INVALID", "UNMATCHED", "INVALID", "INVALID", "OK"]
    # Fractions are kept to 4 places; only extra places are rounded down.
    assert out[0].note == "12.123456 → 12.1234" and out[0].shares == D("12.1234")
    assert out[0].symbol_id is not None
    assert out[1].note == "no shares" and out[5].shares == D("0.4")
    assert out[2].symbol_id is None


def do_import(s, rows, cash_, on=FRI, replace=False):
    import_snapshot(s, account_id=1, rows=preview(s, rows), cash=cash_, on=on, replace=replace)


def test_import_creates_positions_without_stop(s):
    symbol(s, "AAA")
    do_import(s, [row(shares="12.5", cost="10.123456")], {"CAD": D("100")})
    p = s.scalar(select(Position))
    assert (p.shares, p.avg_cost, p.stop_price, p.source, p.status, p.opened_on) == (
        D("12.5"), D("10.1235"), None, "IMPORT", "OPEN", FRI)
    assert p.strategy_id is None
    assert balances(s, account_id=1)["CAD"] == D("100.00")


def test_import_counts_as_flow_not_return(s):
    sym = symbol(s, "AAA")
    load_bars(s, sym, [bar(FRI, 12)])
    s.add(FxRate(date=FRI, usd_cad=D("1.4"), source="t"))
    s.flush()
    do_import(s, [row(shares="10", cost="10")], {"CAD": D("100")})
    flow = s.scalar(select(AccountFlow))
    assert (flow.kind, flow.amount_cad) == ("IMPORT", D("120.00"))  # last close, not avg cost
    v = account_value(s, FRI, account_id=1)
    assert v.total_cad == D("220.00") and net_deposits_cad(s, FRI, account_id=1) == D("220.00")
    snapshot(s, MON, fx_for(MON), account_id=1)
    assert twr(s, FRI, MON, account_id=1) == 0


def test_import_usd_cash_and_holdings_need_rate(s):
    symbol(s, "UUU", "USD")
    with pytest.raises(ValueError, match="no USD/CAD rate"):
        do_import(s, [row("UUU", "USD")], {})
    with pytest.raises(ValueError, match="no USD/CAD rate"):
        do_import(s, [], {"USD": D("5")})
    assert s.scalar(select(Position)) is None
    s.add(FxRate(date=FRI, usd_cad=D("1.5"), source="t"))
    s.flush()
    do_import(s, [row("UUU", "USD", "2", "10")], {"USD": D("50")})
    assert s.scalar(select(AccountFlow.amount_cad)) == D("30.00")
    e = s.scalar(select(CashEntry))
    assert (e.currency, e.kind, e.amount) == ("USD", "DEPOSIT", D("50.00"))


def test_reimport_requires_confirmation(s):
    symbol(s, "AAA")
    do_import(s, [row()], {})
    with pytest.raises(ValueError, match="account is not empty; confirm re-import"):
        do_import(s, [row()], {})
    do_import(s, [], {"CAD": D("5")}, replace=True)


def test_reimport_replaces_and_cancels_orders(s):
    sym = symbol(s, "AAA")
    do_import(s, [row(shares="10", cost="10")], {"CAD": D("50")})
    s.add(Order(account_id=1, symbol_id=sym.id, side="BUY", shares=1, fill_on=MON))
    s.flush()
    do_import(s, [row(shares="4", cost="11")], {"CAD": D("20")}, on=MON, replace=True)
    old, new = s.scalars(select(Position).order_by(Position.id)).all()
    assert (old.status, old.closed_on, new.status, new.shares) == ("REPLACED", MON, "OPEN", 4)
    o = s.scalar(select(Order))
    assert (o.status, o.note) == ("CANCELLED", "cancelled by re-import")
    assert balances(s, account_id=1)["CAD"] == D("20.00")
    kinds = [(f.kind, f.amount_cad) for f in s.scalars(select(AccountFlow).order_by(AccountFlow.id))]
    assert kinds == [("IMPORT", D("100.00")), ("REIMPORT", D("-100.00")), ("IMPORT", D("44.00"))]
    assert "re-import" in {c.note for c in s.scalars(select(CashEntry)) if c.kind == "WITHDRAWAL"}


def test_reimport_releases_signals_of_cancelled_orders(s):  # Minor 1
    from invstr.models import Signal, SignalAction, Strategy

    sym = symbol(s, "AAA")
    do_import(s, [row(shares="10", cost="10")], {"CAD": D("50")})
    st = Strategy(name="S", definition={}, active=True)
    s.add(st)
    s.flush()
    sig = Signal(run_date=FRI, strategy_id=st.id, symbol_id=sym.id, side="BUY",
                 close=D("10"), indicator_value=1.0, rank_score=1.0, status="NEW")
    s.add(sig)
    s.flush()
    s.add(Order(account_id=1, symbol_id=sym.id, side="BUY", shares=1, fill_on=MON,
                signal_id=sig.id))
    s.add(SignalAction(signal_id=sig.id, account_id=1, status="ACTED"))
    s.flush()
    do_import(s, [row(shares="4", cost="11")], {"CAD": D("20")}, on=MON, replace=True)
    assert s.scalar(select(Order)).status == "CANCELLED"
    assert s.get(SignalAction, (sig.id, 1)) is None  # the signal shows again


def test_reimport_same_day_twr_zero(s):
    sym = symbol(s, "AAA")
    load_bars(s, sym, [bar(FRI, 10), bar(MON, 10)])
    s.add(FxRate(date=FRI, usd_cad=D("1.4"), source="t"))
    s.flush()
    do_import(s, [row(shares="10", cost="10")], {"CAD": D("100")})
    do_import(s, [row(shares="3", cost="9")], {"CAD": D("500")}, replace=True)
    snap = snapshot(s, FRI, fx_for(FRI), account_id=1)
    assert snap.total_cad == snap.net_deposits_cad == D("530.00")
    snapshot(s, MON, fx_for(MON), account_id=1)
    assert twr(s, FRI, MON, account_id=1) == 0


def test_reimport_later_day_twr_is_pure_price_return(s):
    sym = symbol(s, "AAA")
    load_bars(s, sym, [bar(FRI, 10), bar(MON, 12)])
    s.add(FxRate(date=FRI, usd_cad=D("1.4"), source="t"))
    s.flush()
    do_import(s, [row(shares="10", cost="10")], {"CAD": D("100")})
    snapshot(s, FRI, fx_for(FRI), account_id=1)
    do_import(s, [row(shares="10", cost="10")], {"CAD": D("100")}, on=MON, replace=True)
    snapshot(s, MON, fx_for(MON), account_id=1)
    # Friday 200 -> Monday 220 on the unchanged holding; the re-import adds no return
    assert twr(s, FRI, MON, account_id=1) == D("0.1")


def test_import_cancels_pending_orders_even_on_empty_account(s):
    sym = symbol(s, "AAA")
    s.add(Order(account_id=1, symbol_id=sym.id, side="BUY", shares=1, fill_on=MON))
    s.flush()
    do_import(s, [row()], {})
    assert s.scalar(select(Order.status)) == "CANCELLED"


@pytest.mark.parametrize("raw, want", [
    (("cnq.to", "", "CAD"), ("CNQ", "TSE", "CAD")),
    (("CNQ.TO", "", "USD"), ("CNQ", "TSE", "CAD")),  # the suffix names the listing's currency
    (("RCI-B.TO", "", "CAD"), ("RCI.B", "TSE", "CAD")),
    (("ABC.V", "", "CAD"), ("ABC", "VENTURE", "CAD")),
    (("XYZ.NE", "", "CAD"), ("XYZ", "NEO", "CAD")),
    (("QQQ", "NASDAQ", "USD"), ("QQQ", "NASDAQ", "USD")),
    (("RCI.B", "TSE", "CAD"), ("RCI.B", "TSE", "CAD")),  # a class share, not a suffix
])
def test_listing_suffixes_normalise(raw, want):
    assert normalize_listing(*raw) == want


def test_suffixed_tickers_match_existing_symbols(s):
    symbol(s, "CNQ")
    [p] = preview(s, [row("CNQ.TO")])
    assert p.status == "OK" and p.symbol_id is not None
    assert (p.row.ticker, p.row.exchange, p.row.currency) == ("CNQ", "TSE", "CAD")


def test_import_refused_with_shorts(s):
    a = symbol(s, "AAA")
    short(s, a, "10", "10", "100")
    s.commit()
    with pytest.raises(ShortsOpen, match="Cover your shorts first"):
        import_snapshot(s, account_id=1, rows=[], cash={}, on=FRI, replace=True)


@pytest.mark.parametrize("side", ["SHORT", "COVER"])
def test_import_refused_with_pending_short_order(s, side):
    a = symbol(s, "AAA")
    s.add(Order(account_id=1, symbol_id=a.id, side=side, shares=D(1), fill_on=MON))
    s.commit()
    with pytest.raises(ShortsOpen):
        import_snapshot(s, account_id=1, rows=[], cash={}, on=FRI, replace=True)
