import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from invstr.db import make_engine, upgrade_to


def test_external_ref_added_unique_and_nullable(tmp_path):
    eng = make_engine(str(tmp_path / "m.db"))
    upgrade_to(eng, "0003")
    with eng.begin() as c:
        c.execute(text("INSERT INTO accounts (id, name, platform, risk_pct, concentration_pct, stop_pct,"
                       " commission_per_trade, fx_fee_kind, fx_fee_value) VALUES"
                       " (1, 'Paper', '', '1', '10', '10', '0', 'PCT', '1.5')"))
    upgrade_to(eng)
    assert "external_ref" in {c["name"] for c in inspect(eng).get_columns("accounts")}
    with eng.begin() as c:
        assert c.execute(text("SELECT external_ref FROM accounts")).scalar() is None
        c.execute(text("INSERT INTO accounts (id, name, platform, risk_pct, concentration_pct, stop_pct,"
                       " commission_per_trade, fx_fee_kind, fx_fee_value, external_ref) VALUES"
                       " (2, 'WS', '', '1', '10', '10', '0', 'PCT', '1.5', 'wealthsimple:X')"))
    with pytest.raises(IntegrityError), eng.begin() as c:
        c.execute(text("UPDATE accounts SET external_ref = 'wealthsimple:X' WHERE id = 1"))
