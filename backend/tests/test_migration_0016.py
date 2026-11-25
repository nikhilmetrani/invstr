from sqlalchemy import inspect, text

from invstr.db import make_engine, upgrade_to
from tests.test_migration_0010 import _downgrade


def test_0016_up_and_down(tmp_path):
    eng = make_engine(str(tmp_path / "m.db"))
    upgrade_to(eng, "0015")
    assert "research_notes" not in inspect(eng).get_table_names()
    with eng.begin() as c:
        c.execute(text("INSERT INTO symbols (id, ticker, exchange, currency, name)"
                       " VALUES (1, 'AAA', '', 'CAD', 'A')"))
    upgrade_to(eng)
    insp = inspect(eng)
    cols = {c["name"] for c in insp.get_columns("research_notes")}
    assert cols == {"id", "symbol_id", "created_at", "stance", "summary", "key_dates", "risks",
                    "sources", "context", "created_by", "reason"}
    with eng.begin() as c:
        c.execute(text("INSERT INTO research_notes (symbol_id, created_at, stance, summary,"
                       " key_dates, risks, sources) VALUES (1, '2026-11-25 10:00:00', 'NEUTRAL',"
                       " 'x', '[]', '[]', '[]')"))
    _downgrade(eng, "0015")
    assert "research_notes" not in inspect(eng).get_table_names()
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM symbols")).scalar() == 1
