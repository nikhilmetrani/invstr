from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from invstr.models import CashEntry, Strategy, Symbol, Trade
from tests.api.test_api import db, make_client
from tests.paper.helpers import FRI, cash_entry, hold, symbol

A = "/api/accounts/1"


@pytest.fixture
def client(tmp_path):
    with make_client(tmp_path) as c:
        yield c


def _sell(s, pos, shares, price, pnl, on=FRI, commission="0"):
    s.add(Trade(position_id=pos.id, side="SELL", shares=Decimal(shares), price=Decimal(price),
                currency=s.get(Symbol, pos.symbol_id).currency, fill_date=on, reason="SIGNAL",
                commission=Decimal(commission), realized_pnl=Decimal(pnl), avg_cost=pos.avg_cost))
    s.flush()


def test_ledger_trade_rows_carry_strategy_symbol_and_pnl_pct(client):
    with db(client) as s:
        st = s.scalar(select(Strategy))
        sym = symbol(s, "AAPL", "USD")
        pos = hold(s, sym, 10, "200", strategy_id=st.id)
        _sell(s, pos, "4", "220", "80.00")
        s.commit()
        sym_id, st_id, st_name = sym.id, st.id, st.name
    sells = [r for r in client.get(f"{A}/ledger").json() if r["type"] == "trade" and r["side"] == "SELL"]
    assert len(sells) == 1
    r = sells[0]
    assert r["symbol_id"] == sym_id and r["strategy_id"] == st_id and r["strategy_name"] == st_name
    assert r["pnl_pct"] == "10.00"  # 80 / (200 * 4)
    assert r["value"] == "880.00"


def test_ledger_manual_trade_has_no_strategy_or_pct_on_buy(client):
    with db(client) as s:
        sym = symbol(s, "SHOP")
        pos = hold(s, sym, 5, "100")
        s.add(Trade(position_id=pos.id, side="BUY", shares=Decimal(5), price=Decimal(100),
                    currency="CAD", fill_date=FRI, reason="MANUAL"))
        s.commit()
    buys = [r for r in client.get(f"{A}/ledger").json() if r["type"] == "trade"]
    assert buys and all(r["strategy_name"] is None and r["pnl_pct"] is None for r in buys)


def test_activity_summary_over_a_period(client):
    with db(client) as s:
        st = s.scalar(select(Strategy))
        usd = symbol(s, "AAPL", "USD")
        cad = symbol(s, "RY")
        p1 = hold(s, usd, 10, "200", on=date(2026, 11, 2), strategy_id=st.id)
        p2 = hold(s, cad, 10, "100", on=date(2026, 11, 2))
        _sell(s, p1, "5", "210", "50.00", on=date(2026, 11, 18))
        _sell(s, p2, "5", "90", "-50.00", on=date(2026, 11, 19))
        _sell(s, p2, "5", "120", "100.00", on=date(2026, 9, 1))  # before the period
        cash_entry(s, "CAD", "-4.95", on=date(2026, 11, 18), kind="COMMISSION")
        cash_entry(s, "USD", "-1.00", on=date(2026, 11, 18), kind="COMMISSION")
        cash_entry(s, "CAD", "-7.50", on=date(2026, 11, 10), kind="FX_CHARGE")
        cash_entry(s, "CAD", "1000", on=date(2026, 11, 12), kind="DEPOSIT")
        cash_entry(s, "CAD", "-200", on=date(2026, 11, 13), kind="WITHDRAWAL")
        s.commit()
    r = client.get(f"{A}/activity/summary?since=2026-11-01")
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["since"] == "2026-11-01"
    assert got["net_deposits_cad"] == "100800.00"  # the starting cash is dated 20 Nov
    assert got["realized_pnl"] == {"CAD": "-50.00", "USD": "50.00"}
    assert got["fees"] == {"CAD": "12.45", "USD": "1.00"}
    assert got["buys"] == 0 and got["sells"] == 2  # hold() books no trade rows for buys


def test_activity_summary_all_time_and_unknown_account(client):
    got = client.get(f"{A}/activity/summary").json()
    assert got["since"] is None
    assert got["net_deposits_cad"] == "100000.00"
    assert got["realized_pnl"] == {"CAD": "0.00", "USD": "0.00"}
    assert client.get("/api/accounts/99/activity/summary").status_code == 404


def test_ledger_csv_lists_every_row(client):
    with db(client) as s:
        sym = symbol(s, "AAPL", "USD")
        pos = hold(s, sym, 10, "200")
        _sell(s, pos, "4", "220", "80.00")
        s.commit()
        n_cash = len(s.scalars(select(CashEntry).where(CashEntry.account_id == 1)).all())
    r = client.get(f"{A}/ledger.csv")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    lines = r.text.strip().splitlines()
    assert lines[0] == "date,type,kind,ticker,side,shares,price,currency,amount,realized_pnl,strategy,note"
    assert len(lines) == 1 + n_cash + 1  # cash entries + one SELL trade
    assert any(",trade,SELL,AAPL,SELL,4,220,USD,,80.00" in ln for ln in lines)


def test_ledger_borrow_fee_rows_carry_position_and_ticker(client):
    with db(client) as s:
        sym = symbol(s, "SHOP")
        pos = hold(s, sym, 5, "100")
        s.add(CashEntry(account_id=1, date=FRI, currency="CAD", amount=Decimal("-0.50"),
                        kind="BORROW_FEE", position_id=pos.id, note="1 night"))
        s.commit()
        pos_id = pos.id
    fees = [r for r in client.get(f"{A}/ledger").json() if r.get("kind") == "BORROW_FEE"]
    assert len(fees) == 1
    assert fees[0]["position_id"] == pos_id and fees[0]["ticker"] == "SHOP"
    deposits = [r for r in client.get(f"{A}/ledger").json() if r.get("kind") == "DEPOSIT"]
    assert all(r["position_id"] is None and r["ticker"] is None for r in deposits)
