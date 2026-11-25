from datetime import date, datetime

from invstr.engine.daily_run import HISTORY_CHANGED, RUN_LOCK
from invstr.models import Account, Run, SettingKV
from invstr.services.notifications import DISMISSED_KEY, holders_by_ticker, notifications_for
from tests.api.test_api import FRI, SAT, client, db  # noqa: F401
from tests.paper.helpers import hold, symbol

FRESH = "missed:2026-11-20:2026-11-20"


def status(client):  # noqa: F811
    return client.get("/api/status").json()


def keys(items):
    return [n["key"] for n in items]


def dismiss(client, ks):  # noqa: F811
    return client.post("/api/notifications/dismiss", json={"keys": ks})


def restore(client, ks):  # noqa: F811
    return client.post("/api/notifications/restore", json={"keys": ks})


def stored(client):  # noqa: F811
    with db(client) as s:
        row = s.get(SettingKV, DISMISSED_KEY)
        return None if row is None else row.value


def test_dismiss_moves_item_to_dismissed_and_restore_moves_it_back(client):  # noqa: F811
    assert keys(status(client)["notifications"]) == [FRESH]
    r = dismiss(client, [FRESH])
    assert r.status_code == 200
    body = r.json()
    assert body["notifications"] == [] and keys(body["dismissed"]) == [FRESH]
    st = status(client)
    assert st["notifications"] == [] and keys(st["dismissed"]) == [FRESH]
    body = restore(client, [FRESH]).json()
    assert keys(body["notifications"]) == [FRESH] and body["dismissed"] == []
    st = status(client)
    assert keys(st["notifications"]) == [FRESH] and st["dismissed"] == []


def test_unknown_key_is_ok_and_not_stored(client):  # noqa: F811
    r = dismiss(client, ["nope"])
    assert r.status_code == 200
    assert keys(r.json()["notifications"]) == [FRESH] and r.json()["dismissed"] == []
    assert stored(client) == "[]"
    restore(client, ["nope"])
    assert stored(client) == "[]"


def test_reads_never_write(client):  # noqa: F811
    status(client)
    assert stored(client) is None


def test_write_prunes_keys_that_are_no_longer_active(client):  # noqa: F811
    dismiss(client, [FRESH])
    with db(client) as s:
        s.add(Run(market_date=FRI, started_at=datetime(2026, 11, 20, 22), status="OK"))
        s.commit()
    assert status(client)["dismissed"] == []
    dismiss(client, ["nope"])
    assert stored(client) == "[]"


def test_a_grown_missed_range_shows_again(client):  # noqa: F811
    with db(client) as s:
        s.add(Run(market_date=date(2026, 11, 18), started_at=datetime(2026, 11, 19), status="OK"))
        s.commit()
    old = "missed:2026-11-19:2026-11-20"
    assert keys(status(client)["notifications"]) == [old]
    dismiss(client, [old])
    assert status(client)["notifications"] == []
    # the app is still off a day later: the range is 19-20 and the new run day makes a new key
    later = datetime(2026, 11, 24, 18, 0, tzinfo=SAT.tzinfo)
    client.app.state.clock = lambda: later
    st = status(client)
    assert keys(st["notifications"]) == ["missed:2026-11-19:2026-11-24"]
    assert st["dismissed"] == []


def test_body_validation(client):  # noqa: F811
    assert dismiss(client, []).status_code == 422
    assert restore(client, []).status_code == 422
    assert dismiss(client, [""]).status_code == 422
    assert dismiss(client, ["k"] * 51).status_code == 422
    assert client.post("/api/notifications/dismiss", json={"keys": [1]}).status_code == 422
    assert client.post("/api/notifications/dismiss", json={}).status_code == 422
    assert dismiss(client, [f"k{i}" for i in range(50)]).status_code == 200


def test_holders_ignore_replay_accounts_and_closed_positions(client):  # noqa: F811
    with db(client) as s:
        sym = symbol(s, "SHOP")
        replay = Account(name="replay", kind="REPLAY")
        s.add(replay)
        s.flush()
        hold(s, sym, 5, "10", account_id=replay.id)
        closed = hold(s, sym, 5, "10")
        closed.status = "CLOSED"
        s.commit()
        assert holders_by_ticker(s) == {}
        hold(s, sym, 5, "10")
        s.commit()
        assert holders_by_ticker(s) == {"SHOP": [(1, "Paper account", sym.id, "INVESTING")]}


def test_notifications_for_links_open_holdings_and_retries_a_partial_day(client):  # noqa: F811
    with db(client) as s:
        sym = symbol(s, "SHOP")
        hold(s, sym, 5, "10")
        s.add(Run(market_date=FRI, started_at=datetime(2026, 11, 20, 22), status="PARTIAL",
                  message=HISTORY_CHANGED.format("SHOP"), missing_symbols=["ZZZ"]))
        s.commit()
        items = {n["key"]: n for n in notifications_for(s, SAT)}
        assert items["missing:2026-11-20:ZZZ"]["actions"] == [{"kind": "run", "label": "Retry now"}]
        [link] = [a for a in items["history:2026-11-20:SHOP"]["actions"]]
        assert link["label"] == "Open SHOP in Paper account"
        assert link["to"] == f"/a/1#holding-{sym.id}"


def test_running_catch_up_hides_missed_items(client):  # noqa: F811
    assert keys(status(client)["notifications"]) == [FRESH]
    assert RUN_LOCK.acquire()
    try:
        assert status(client)["notifications"] == []
    finally:
        RUN_LOCK.release()
    assert keys(status(client)["notifications"]) == [FRESH]


def test_missed_gap_between_two_ok_days_has_no_actions(client):  # noqa: F811
    with db(client) as s:
        for d in (date(2026, 11, 16), FRI):
            s.add(Run(market_date=d, started_at=datetime(2026, 11, 20, 22), status="OK"))
        s.commit()
    [n] = status(client)["notifications"]
    assert n["key"] == "missed:2026-11-17:2026-11-19"
    assert n["actions"] == []
