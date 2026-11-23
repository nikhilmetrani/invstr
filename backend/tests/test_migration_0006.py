from alembic.config import Config
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from alembic import command
from invstr.db import _BACKEND_DIR, init_db, make_engine, upgrade_to
from invstr.models import Account, Strategy


def _downgrade(eng, rev):
    cfg = Config(str(_BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(_BACKEND_DIR / "alembic"))
    with eng.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, rev)


def _seed_0005(eng):
    upgrade_to(eng, "0005")
    with eng.begin() as c:
        c.execute(text("INSERT INTO accounts (id, name, platform, risk_pct, concentration_pct, stop_pct,"
                       " commission_per_trade, fx_fee_kind, fx_fee_value) VALUES"
                       " (1, 'Paper', '', '1', '10', '10', '0', 'PCT', '1.5')"))
        c.execute(text("INSERT INTO strategies (id, name, definition, active) VALUES (1, 'S', '{}', 1)"))


def test_upgrade_adds_columns_with_defaults(tmp_path):
    eng = make_engine(str(tmp_path / "m.db"))
    _seed_0005(eng)
    upgrade_to(eng)
    with Session(eng) as s:
        st = s.scalar(select(Strategy))
        assert st.watchlist_ids == []
        assert st.archived is False
        assert st.created_at is not None
        assert s.scalar(select(Account)).auto_trade is False


def test_downgrade_drops_columns(tmp_path):
    eng = make_engine(str(tmp_path / "m.db"))
    _seed_0005(eng)
    upgrade_to(eng)
    _downgrade(eng, "0005")
    with eng.connect() as c:
        scols = {r[1] for r in c.execute(text("PRAGMA table_info(strategies)"))}
        acols = {r[1] for r in c.execute(text("PRAGMA table_info(accounts)"))}
    assert not scols & {"watchlist_ids", "archived", "created_at"}
    assert "auto_trade" not in acols


def test_new_strategy_via_orm_gets_created_at(tmp_path):
    eng = make_engine(str(tmp_path / "m.db"))
    init_db(eng)
    with Session(eng) as s:
        s.add(Strategy(name="N", definition={}))
        s.commit()
        assert s.scalar(select(Strategy)).created_at is not None
