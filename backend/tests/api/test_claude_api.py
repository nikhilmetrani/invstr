from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select

from invstr.models import AccountStrategy, ClaudeAction, Order, Trade
from invstr.services.claude_actions import record_action
from invstr.services.scorecard import scorecard
from invstr.services.strategies import start_strategy_test
from invstr.strategies import create_strategy
from invstr.strategy.rules import SEED_RSI_DEF
from tests.api.test_api import client, db  # noqa: F401
from tests.paper.helpers import FRI, MON, bar, hold, load_bars, symbol

SINCE = date(2026, 11, 10)


def sell(s, pos, pnl, on=FRI, avg="10", shares=10):
    s.add(Trade(position_id=pos.id, side="SELL", shares=Decimal(shares), price=Decimal(11),
                currency="CAD", fill_date=on, reason="MANUAL", realized_pnl=Decimal(pnl),
                avg_cost=Decimal(avg)))


def seed(s):
    sym = symbol(s, "AAA")
    load_bars(s, sym, [bar(FRI, 12)])
    s.add(Order(account_id=1, symbol_id=sym.id, side="BUY", shares=Decimal(1), fill_on=MON,
                status="FILLED", created_by="claude", reason="r",
                created_at=datetime(2026, 11, 10, 15, 0)))
    win = hold(s, sym, 10, "10", on=SINCE)
    win.created_by, win.status = "claude", "CLOSED"
    loss = hold(s, sym, 10, "10", on=SINCE)
    loss.created_by, loss.status = "claude", "CLOSED"
    open_ = hold(s, sym, 10, "10", on=SINCE)
    open_.created_by = "claude"
    sell(s, win, "100")
    sell(s, loss, "-50")
    owner = hold(s, sym, 10, "10", on=SINCE)
    owner.status = "CLOSED"
    sell(s, owner, "30")
    old = hold(s, sym, 10, "10", on=date(2026, 11, 1))
    old.status = "CLOSED"
    sell(s, old, "500", on=date(2026, 11, 2))  # before the first Claude order
    imported = hold(s, sym, 10, "10", on=SINCE)
    imported.source, imported.status = "IMPORT", "CLOSED"
    sell(s, imported, "999")
    owner_open = hold(s, sym, 5, "10", on=SINCE)  # open: (12-10)*5 = 10
    strat = hold(s, sym, 10, "10", on=SINCE, strategy_id=1)  # a strategy's, not manual
    strat.status = "CLOSED"
    sell(s, strat, "777")
    s.flush()
    return owner_open


def test_scorecard_empty(client):  # noqa: F811
    with db(client) as s:
        out = scorecard(s, MON)
    assert out["since"] is None
    assert out["positions"]["claude"]["closed"] == 0
    assert out["strategies"] == {"claude": [], "owner": [], "mixed": []}
    assert client.get("/api/claude/scorecard").json()["since"] is None


def test_scorecard_numbers(client):  # noqa: F811
    with db(client) as s:
        seed(s)
        mine = create_strategy(s, name="Mine", definition=SEED_RSI_DEF, watchlist_ids=[],
                               created_by="claude", reason="why")
        theirs = create_strategy(s, name="Theirs", definition=SEED_RSI_DEF, watchlist_ids=[])
        a = start_strategy_test(s, mine.id, today=MON)
        b = start_strategy_test(s, theirs.id, today=MON)
        s.commit()
        names = (a.name, b.name)
        out = scorecard(s, MON)
    assert out["since"] == "2026-11-10"
    c, o = out["positions"]["claude"], out["positions"]["owner"]
    assert (c["closed"], c["win_rate"], c["realized_cad"], c["open_pnl_cad"]) == (
        2, "50.00", "50.00", "20.00")
    assert (o["closed"], o["win_rate"], o["realized_cad"], o["open_pnl_cad"]) == (
        1, "100.00", "30.00", "10.00")
    assert [r["name"] for r in out["strategies"]["claude"]] == [names[0]]
    assert [r["name"] for r in out["strategies"]["owner"]] == [names[1]]
    assert client.get("/api/claude/scorecard").json()["since"] == "2026-11-10"


def test_scorecard_strategies_only_test_accounts_and_mixed(client):  # noqa: F811
    with db(client) as s:
        mine = create_strategy(s, name="Mine", definition=SEED_RSI_DEF, watchlist_ids=[],
                               created_by="claude", reason="why")
        theirs = create_strategy(s, name="Theirs", definition=SEED_RSI_DEF, watchlist_ids=[])
        # account 1 (not a "Paper test" account) runs a Claude strategy: not listed
        s.add(AccountStrategy(account_id=1, strategy_id=mine.id))
        acc = start_strategy_test(s, mine.id, today=MON)
        s.add(AccountStrategy(account_id=acc.id, strategy_id=theirs.id))  # now mixed
        only = start_strategy_test(s, theirs.id, today=MON)
        s.flush()
        ids = (acc.id, only.id)
        out = scorecard(s, MON)
    assert out["strategies"]["claude"] == []
    assert [r["account_id"] for r in out["strategies"]["mixed"]] == [ids[0]]
    assert [r["account_id"] for r in out["strategies"]["owner"]] == [ids[1]]


def test_views_carry_created_by_and_reason(client):  # noqa: F811
    with db(client) as s:
        sym = symbol(s, "BBB")
        load_bars(s, sym, [bar(FRI, 12)])
        pos = hold(s, sym, 10, "10")
        pos.created_by, pos.reason = "claude", "dip"
        sell(s, pos, "5")
        create_strategy(s, name="C", definition=SEED_RSI_DEF, watchlist_ids=[],
                        created_by="claude", reason="because")
        s.commit()
    strat = next(r for r in client.get("/api/strategies").json() if r["name"] == "C")
    assert (strat["created_by"], strat["reason"]) == ("claude", "because")
    ledger = client.get("/api/accounts/1/ledger").json()
    t = next(r for r in ledger if r["type"] == "trade")
    assert (t["created_by"], t["created_reason"], t["reason"]) == ("claude", "dip", "MANUAL")
    p = client.get("/api/accounts/1/dashboard").json()["positions"][0]
    assert (p["created_by"], p["reason"]) == ("claude", "dip")


def test_actions_api_pages_newest_first(client):  # noqa: F811
    assert client.get("/api/claude/actions").json() == {"total": 0, "offset": 0, "actions": []}
    with db(client) as s:
        for i in range(3):
            record_action(s, tool="pause", summary=f"S{i}", reason="r",
                          now=datetime(2026, 11, 23, 12, i), account_id=1)
        s.commit()
        assert s.scalar(select(ClaudeAction.id).limit(1)) is not None
    out = client.get("/api/claude/actions?limit=2").json()
    assert out["total"] == 3 and [a["summary"] for a in out["actions"]] == ["S2", "S1"]
    assert out["actions"][0]["created_at"].endswith("Z")
    assert out["actions"][0]["account_id"] == 1
    out = client.get("/api/claude/actions?limit=2&offset=2").json()
    assert [a["summary"] for a in out["actions"]] == ["S0"]


def test_actions_api_filters_by_account_keeping_unscoped_rows(client):  # noqa: F811
    with db(client) as s:
        for summary, acc in [("on1", 1), ("on2", 2), ("none", None)]:
            record_action(s, tool="t", summary=summary, reason="r",
                          now=datetime(2026, 11, 23, 12), account_id=acc)
        s.commit()
    out = client.get("/api/claude/actions?account_id=1").json()
    assert out["total"] == 2 and [a["summary"] for a in out["actions"]] == ["none", "on1"]
    assert client.get("/api/claude/actions").json()["total"] == 3


def test_summary_marks_a_claude_test_account(client):  # noqa: F811
    with db(client) as s:
        mine = create_strategy(s, name="Mine", definition=SEED_RSI_DEF, watchlist_ids=[],
                               created_by="claude", reason="why")
        acc = start_strategy_test(s, mine.id, today=MON)
        s.commit()
        acc_id = acc.id
    rows = {r["account_id"]: r for r in client.get("/api/accounts/summary").json()}
    assert (rows[acc_id]["created_by"], rows[acc_id]["reason"]) == ("claude", "why")
    assert rows[1]["created_by"] is None


def test_scorecard_ignores_day_and_replay_accounts(client):  # noqa: F811
    from invstr.accounts import create_account
    with db(client) as s:
        seed(s)
        base = scorecard(s, MON)
        sym = symbol(s, "DDD")
        load_bars(s, sym, [bar(FRI, 12)])
        mine = create_strategy(s, name="Mine", definition=SEED_RSI_DEF, watchlist_ids=[],
                               created_by="claude", reason="why")
        for kind in ("DAY", "REPLAY"):
            acc = create_account(s, f"X {kind}", kind=kind)
            acc.platform, acc.auto_trade = "Paper test", True
            s.add(AccountStrategy(account_id=acc.id, strategy_id=mine.id))
            for created_by, strat in (("claude", None), (None, None)):
                p = hold(s, sym, 10, "10", on=SINCE, account_id=acc.id)
                p.created_by, p.strategy_id = created_by, strat
        s.commit()
        out = scorecard(s, MON)
    assert out["positions"] == base["positions"]
    assert out["strategies"] == base["strategies"]
