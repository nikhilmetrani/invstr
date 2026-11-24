from sqlalchemy import inspect

from invstr.db import make_engine, upgrade_to
from tests.test_migration_0010 import _downgrade

REPLAY = {"kind", "stocks", "definition", "months", "cash_cad", "cash_usd"}


def _cols(eng, table):
    return {c["name"] for c in inspect(eng).get_columns(table)}


def test_0013_adds_and_drops_replay_columns_and_signal_scope(tmp_path):
    eng = make_engine(str(tmp_path / "m.db"))
    upgrade_to(eng, "0012")
    assert not REPLAY & _cols(eng, "day_replays")
    assert "replay_id" not in _cols(eng, "signals")
    upgrade_to(eng)
    assert REPLAY <= _cols(eng, "day_replays")
    assert "replay_id" in _cols(eng, "signals")
    names = {i["name"] for i in inspect(eng).get_indexes("signals")}
    assert {"uq_signals_buy", "uq_signals_sell", "uq_replay_signals_buy",
            "uq_replay_signals_sell"} <= names
    _downgrade(eng, "0012")
    assert not REPLAY & _cols(eng, "day_replays")
    assert "replay_id" not in _cols(eng, "signals")
    names = {i["name"] for i in inspect(eng).get_indexes("signals")}
    assert {"uq_signals_buy", "uq_signals_sell"} <= names
    assert not {"uq_replay_signals_buy", "uq_replay_signals_sell"} & names
    eng.dispose()
