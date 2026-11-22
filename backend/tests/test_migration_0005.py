from decimal import Decimal

from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session

from invstr.db import make_engine, upgrade_to
from invstr.models import Position


def test_whole_shares_become_exact_decimal_text(tmp_path):
    eng = make_engine(str(tmp_path / "m.db"))
    upgrade_to(eng, "0004")
    with eng.begin() as c:
        c.execute(text("INSERT INTO accounts (id, name, platform, risk_pct, concentration_pct, stop_pct,"
                       " commission_per_trade, fx_fee_kind, fx_fee_value) VALUES"
                       " (1, 'Paper', '', '1', '10', '10', '0', 'PCT', '1.5')"))
        c.execute(text("INSERT INTO symbols (id, ticker, currency, exchange, name) VALUES (1, 'A', 'CAD', '', 'A')"))
        c.execute(text("INSERT INTO positions (id, account_id, symbol_id, shares, avg_cost, opened_on, status, source)"
                       " VALUES (1, 1, 1, 12, '10', '2026-11-20', 'OPEN', 'APP')"))
    upgrade_to(eng)
    cols = {c["name"]: c for c in inspect(eng).get_columns("positions")}
    assert "VARCHAR" in str(cols["shares"]["type"]).upper()
    with eng.connect() as c:
        assert c.execute(text("SELECT typeof(shares), shares FROM positions")).one() == ("text", "12")
    with Session(eng) as s:
        p = s.scalar(select(Position))
        assert p.shares == Decimal(12)
        p.shares = Decimal("12.5")
        s.commit()
        s.refresh(p)
        assert p.shares == Decimal("12.5")
