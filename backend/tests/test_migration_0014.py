import json

from sqlalchemy import inspect, text

from invstr.db import make_engine, upgrade_to
from tests.test_migration_0010 import _downgrade

STOCKS = {"watchlists_all", "watchlist_ids", "scan_on", "scan_markets", "scan_top_n"}


def _cols(eng, table):
    return {c["name"] for c in inspect(eng).get_columns(table)}


def _account(c, aid, kind):
    c.execute(text(
        "INSERT INTO accounts (id, name, platform, risk_pct, concentration_pct, stop_pct,"
        " commission_per_trade, fx_fee_kind, fx_fee_value, kind) VALUES"
        f" ({aid}, 'A{aid}', 'paper', '1', '10', '10', '0', 'PCT', '0', '{kind}')"))


def _strategy(c, sid, kind, lists, definition):
    c.execute(text("INSERT INTO strategies (id, name, definition, active, kind, watchlist_ids)"
                   " VALUES (:id, :name, :d, 1, :kind, :lists)"),
              {"id": sid, "name": f"S{sid}", "d": json.dumps(definition), "kind": kind,
               "lists": json.dumps(lists)})


def _assign(c, aid, sid):
    c.execute(text(f"INSERT INTO account_strategies VALUES ({aid}, {sid})"))


def _seeded(tmp_path):
    eng = make_engine(str(tmp_path / "m.db"))
    upgrade_to(eng, "0013")
    with eng.begin() as c:
        for wid in (1, 2, 3):
            c.execute(text(f"INSERT INTO watchlists (id, name) VALUES ({wid}, 'W{wid}')"))
        invest = {"buy_all": [], "sell_any": [], "stop_pct": 10}
        _strategy(c, 1, "INVESTING", [1, 2], invest)
        _strategy(c, 2, "INVESTING", [], invest)
        _strategy(c, 3, "DAY", [], {"markets": ["US"], "use_scan": True, "top_n": 15,
                                    "bar_minutes": 1})
        _strategy(c, 4, "DAY", [3], {"markets": ["CA"], "use_scan": False, "top_n": 30,
                                     "bar_minutes": 5})
        _account(c, 1, "INVESTING")  # a strategy on [1, 2]
        _assign(c, 1, 1)
        _account(c, 2, "INVESTING")  # a strategy on [] (all watchlists)
        _assign(c, 2, 2)
        _account(c, 3, "INVESTING")  # no strategies
        _account(c, 4, "DAY")  # a scan strategy, no lists
        _assign(c, 4, 3)
        _account(c, 5, "DAY")  # a scan strategy plus one on list 3 without the scan
        _assign(c, 5, 3)
        _assign(c, 5, 4)
        _strategy(c, 5, "DAY", [], {"markets": ["US", "CA"], "use_scan": True, "top_n": 15,
                                    "bar_minutes": 1})
        _account(c, 6, "DAY")  # a scan over two markets: top_n 15 in all
        _assign(c, 6, 5)
    return eng


def _stocks(eng):
    with eng.connect() as c:
        rows = c.execute(text("SELECT id, watchlists_all, watchlist_ids, scan_on, scan_markets,"
                              " scan_top_n FROM accounts ORDER BY id")).all()
    return {r[0]: (bool(r[1]), json.loads(r[2]), bool(r[3]), json.loads(r[4]), r[5])
            for r in rows}


def test_0014_moves_stock_choice_from_strategies_to_accounts(tmp_path):
    eng = _seeded(tmp_path)
    upgrade_to(eng)
    got = _stocks(eng)
    assert got[1] == (False, [1, 2], False, ["US", "CA"], 10)
    assert got[2] == (True, [], False, ["US", "CA"], 10)
    assert got[3] == (True, [], False, ["US", "CA"], 10)
    assert got[4] == (False, [], True, ["US"], 15)
    assert got[5] == (False, [3], True, ["US"], 15)
    assert got[6] == (False, [], True, ["US", "CA"], 8)  # per market: ceil(15 / 2), about 15 in all
    assert "watchlist_ids" not in _cols(eng, "strategies")
    with eng.connect() as c:
        defs = {i: json.loads(d) for i, d in c.execute(text(
            "SELECT id, definition FROM strategies WHERE kind = 'DAY'"))}
    assert defs[3] == {"markets": ["US"], "bar_minutes": 1}
    assert defs[4] == {"markets": ["CA"], "bar_minutes": 5}
    eng.dispose()


def test_0014_downgrade_restores_strategy_column_and_day_keys(tmp_path):
    eng = _seeded(tmp_path)
    upgrade_to(eng)
    assert STOCKS <= _cols(eng, "accounts")
    _downgrade(eng, "0013")
    assert not STOCKS & _cols(eng, "accounts")
    assert "watchlist_ids" in _cols(eng, "strategies")
    with eng.connect() as c:
        defs = {i: json.loads(d) for i, d in c.execute(text(
            "SELECT id, definition FROM strategies WHERE kind = 'DAY'"))}
        lists = set(c.scalars(text("SELECT watchlist_ids FROM strategies")))
    assert lists == {"[]"}
    assert defs[3]["use_scan"] is True and defs[3]["top_n"] == 15
    assert defs[4]["use_scan"] is True and defs[4]["top_n"] == 15  # best effort: from account 5
    assert defs[5]["top_n"] == 16  # 8 a day in each of two markets
    upgrade_to(eng)  # and up again
    assert STOCKS <= _cols(eng, "accounts")
    eng.dispose()
