import json

from sqlalchemy import text
from sqlalchemy.orm import Session

from invstr.day.replay import replay_result
from invstr.db import make_engine, upgrade_to
from tests.test_migration_0010 import _downgrade
from tests.test_migration_0013 import _cols
from tests.test_migration_0014 import _account, _strategy

CHOICE = {"watchlists_all", "watchlist_ids", "scan_on", "scan_markets", "scan_top_n", "broader"}


def _replay(c, rid, kind, stocks, account_id, strategy_id):
    c.execute(text(
        "INSERT INTO day_replays (id, strategy_id, account_id, days, start, \"end\", kind,"
        " stocks, status, message, source_note) VALUES (:id, :sid, :aid, 5, '2026-11-02',"
        " '2026-11-06', :kind, :stocks, 'DONE', '', '')"),
        {"id": rid, "sid": strategy_id, "aid": account_id, "kind": kind, "stocks": stocks})


def _seeded(tmp_path):
    eng = make_engine(str(tmp_path / "m.db"))
    upgrade_to(eng, "0013")
    with eng.begin() as c:
        c.execute(text("INSERT INTO watchlists (id, name) VALUES (3, 'W3')"))
        _strategy(c, 1, "INVESTING", [], {"buy_all": [], "sell_any": [], "stop_pct": 10})
        _strategy(c, 2, "DAY", [], {"markets": ["CA"], "use_scan": True, "bar_minutes": 1})
        for aid in range(1, 6):
            _account(c, aid, "REPLAY")
    upgrade_to(eng, "0014")
    with eng.begin() as c:
        # replay 5's account holds a choice copied by a replay started after 0014
        c.execute(text("UPDATE accounts SET watchlists_all = 0, watchlist_ids = '[3]',"
                       " scan_on = 1, scan_markets = '[\"US\"]', scan_top_n = 7 WHERE id = 5"))
        _replay(c, 1, "INVESTING", "STRATEGY", 1, 1)
        _replay(c, 2, "INVESTING", "BROADER", 2, 1)
        _replay(c, 3, "DAY", "BROADER", 3, 2)  # 0013: BROADER = a scanning day strategy
        _replay(c, 4, "DAY", "STRATEGY", 4, 2)
        _replay(c, 5, "DAY", "STRATEGY", 5, 2)
    return eng


def _choices(eng):
    with eng.connect() as c:
        rows = c.execute(text(
            "SELECT id, watchlists_all, watchlist_ids, scan_on, scan_markets, scan_top_n,"
            " broader FROM day_replays ORDER BY id")).all()
    return {r[0]: (bool(r[1]), json.loads(r[2]), bool(r[3]), json.loads(r[4]), r[5],
                   bool(r[6])) for r in rows}


def test_0015_maps_old_replays_to_a_stock_choice(tmp_path):
    eng = _seeded(tmp_path)
    upgrade_to(eng)
    got = _choices(eng)
    assert got[1] == (True, [], False, ["US", "CA"], 10, False)
    assert got[2] == (True, [], False, ["US", "CA"], 10, True)  # BROADER -> broader list
    # pre-0014 day replays: no watchlists (their strategy's lists are gone; none picked was none)
    assert got[3] == (False, [], True, ["CA"], 20, False)  # scan-only, in its strategy's markets
    assert got[4] == (False, [], False, ["US", "CA"], 10, False)
    assert got[5] == (False, [3], True, ["US"], 7, False)  # from its account
    with Session(eng) as s:  # an old BROADER row still opens
        row = replay_result(s, 2, full=False)
        assert (row["stocks"], row["broader"], row["watchlists_all"]) == ("BROADER", True, True)
        three = replay_result(s, 3)
        assert (three["scan_on"], three["watchlists_all"]) == (True, False)
    eng.dispose()


def test_0015_downgrade_keeps_stocks_best_effort(tmp_path):
    eng = _seeded(tmp_path)
    upgrade_to(eng)
    assert CHOICE <= _cols(eng, "day_replays")
    with eng.begin() as c:
        c.execute(text("UPDATE day_replays SET stocks = 'STRATEGY'"))  # as the app now sets it
        c.execute(text("UPDATE day_replays SET broader = 1 WHERE id = 1"))
    _downgrade(eng, "0014")
    assert not CHOICE & _cols(eng, "day_replays")
    with eng.connect() as c:
        stocks = dict(c.execute(text("SELECT id, stocks FROM day_replays")).all())
    assert stocks == {1: "BROADER", 2: "BROADER", 3: "BROADER", 4: "STRATEGY", 5: "BROADER"}
    upgrade_to(eng)
    assert CHOICE <= _cols(eng, "day_replays")
    eng.dispose()
