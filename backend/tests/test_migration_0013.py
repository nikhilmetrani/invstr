from sqlalchemy import inspect, text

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


def test_0013_labels_existing_scan_day_replays_broader(tmp_path):
    """Day replays of a use_scan strategy ran over the broader list before 0013."""
    eng = make_engine(str(tmp_path / "m.db"))
    upgrade_to(eng, "0012")
    with eng.begin() as c:
        c.execute(text(
            "INSERT INTO accounts (id, name, platform, risk_pct, concentration_pct, stop_pct,"
            " commission_per_trade, fx_fee_kind, fx_fee_value, kind) VALUES"
            " (1, 'R', 'paper', '1', '10', '10', '0', 'PCT', '0', 'REPLAY')"))
        for sid, scan in ((1, "true"), (2, "false")):
            c.execute(text(
                "INSERT INTO strategies (id, name, definition, active, kind) VALUES"
                f" ({sid}, 'S{sid}', '{{\"use_scan\": {scan}}}', 1, 'DAY')"))
        c.execute(text("INSERT INTO strategies (id, name, definition, active, kind) VALUES"
                       " (3, 'S3', '{\"stop_pct\": 10}', 1, 'INVESTING')"))
        for rid in (1, 2, 3):
            c.execute(text(
                "INSERT INTO day_replays (id, strategy_id, account_id, days, start, \"end\")"
                f" VALUES ({rid}, {rid}, 1, 5, '2026-11-02', '2026-11-06')"))
    upgrade_to(eng)
    with eng.connect() as c:
        rows = dict(c.execute(text("SELECT id, stocks FROM day_replays")).all())
    assert rows == {1: "BROADER", 2: "STRATEGY", 3: "STRATEGY"}
    eng.dispose()
