"""Morning scan visibility: per-account state, picks with today's tags, history and retry."""

import threading
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select

from invstr.accounts import create_account
from invstr.calendar import TORONTO
from invstr.day.live import DAY_LOCK
from invstr.day.scan import unavailable_text
from invstr.models import (
    Account,
    AccountStrategy,
    DayEvent,
    DayScan,
    Position,
    Run,
    Signal,
    Strategy,
    Symbol,
)
from tests.api.test_api import db, make_client
from tests.day.test_orders import utc
from tests.day.test_scan import FakeIntraday, hit

MON = date(2026, 11, 23)
FRI = date(2026, 11, 20)
SAT = date(2026, 11, 21)


def at(day, hh, mm=0):
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=TORONTO)


@pytest.fixture
def client(tmp_path):
    with make_client(tmp_path, now=at(MON, 9, 0)) as c:
        with db(c) as s:
            acc = s.get(Account, 1)
            acc.scan_on = True
            acc.scan_markets = ["US", "CA"]
            acc.scan_top_n = 2
            s.commit()
        yield c


def set_now(client, when):
    client.app.state.clock = lambda: when


def stock(s, ticker, ccy="USD"):
    sym = Symbol(ticker=ticker, currency=ccy, exchange="", name=ticker)
    s.add(sym)
    s.flush()
    return sym


def scan_rows(s, day, market, tickers, source="ibkr"):
    ccy = "USD" if market == "US" else "CAD"
    out = []
    for rank, t in enumerate(tickers, start=1):
        sym = stock(s, t, ccy)
        s.add(DayScan(date=day, market=market, symbol_id=sym.id, rank=rank, gap_pct=2.5,
                      rel_volume=3.0 - rank / 10, source=source, reason="r"))
        out.append(sym)
    s.flush()
    return out


def event(s, day, hh, mm, kind, text):
    s.add(DayEvent(ts=utc(f"{hh}:{mm:02d}", day), kind=kind, text=text))


def get(client, path="/api/accounts/1/scan", **params):
    r = client.get(path, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_off_when_scan_is_off(client):
    with db(client) as s:
        s.get(Account, 1).scan_on = False
        s.commit()
    assert get(client)["state"] == "OFF"


def test_idle_when_account_has_no_strategy(client):
    with db(client) as s:
        s.query(AccountStrategy).filter_by(account_id=1).delete()
        s.commit()
    assert get(client)["state"] == "IDLE"


def test_closed_on_weekend_and_for_unopen_markets(client):
    out = get(client, date=SAT.isoformat())
    assert out["state"] == "CLOSED" and out["picks"] == []
    with db(client) as s:
        s.get(Account, 1).scan_markets = ["CA"]
        s.commit()
    # 2026-11-26 is a normal day; Thanksgiving (US) is that Thursday, TSX is open.
    assert get(client, date="2026-11-26")["state"] == "WAITING"
    with db(client) as s:
        s.get(Account, 1).scan_markets = ["US"]
        s.commit()
    assert get(client, date="2026-11-26")["state"] == "CLOSED"


def test_waiting_before_the_scan_then_not_run_after_1030(client):
    out = get(client)
    assert out["state"] == "WAITING" and out["markets"] == ["US", "CA"] and out["top_n"] == 2
    set_now(client, at(MON, 10, 29))
    assert get(client)["state"] == "WAITING"
    set_now(client, at(MON, 10, 30))
    out = get(client)  # the market is still open: the app can still scan
    assert out["state"] == "LATE" and out["failed"] == [] and out["late"] == ["US", "CA"]
    assert out["pending"] == ["US", "CA"]
    set_now(client, at(MON, 16, 0))
    out = get(client)  # the market has closed without a scan
    assert out["state"] == "NOT_RUN" and out["failed"][0]["reason"].startswith("It hadn't run")
    assert out["failed"][0]["open"] is False and out["late"] == []
    assert get(client, date=FRI.isoformat())["state"] == "NOT_RUN"


def test_ran_with_top_n_picks_and_source(client):
    with db(client) as s:
        scan_rows(s, MON, "US", ["AAA", "BBB", "CCC"])
        scan_rows(s, MON, "CA", ["DDD"], source="yahoo")
        event(s, MON, 9, 50, "SCAN", "Morning scan: 3 stocks in play (US 2, TSX 1), from IBKR")
        s.commit()
    set_now(client, at(MON, 11, 0))
    out = get(client)
    assert out["state"] == "RAN" and out["failed"] == [] and out["pending"] == []
    assert out["scanned_at"].startswith("2026-11-23T14:50:00")
    assert out["sources"] == ["ibkr", "yahoo"]
    assert [(p["market"], p["rank"], p["ticker"]) for p in out["picks"]] == [
        ("US", 1, "AAA"), ("US", 2, "BBB"), ("CA", 1, "DDD")]
    assert out["picks"][0]["gap_pct"] == 2.5 and out["picks"][0]["rel_volume"] == 2.9


def test_pending_lists_open_markets_not_yet_scanned_and_not_failed(client):
    assert get(client)["pending"] == ["US", "CA"]
    with db(client) as s:
        scan_rows(s, MON, "US", ["AAA"])
        event(s, MON, 9, 50, "SCAN", "Morning scan: 1 stocks in play (US 1), from IBKR")
        s.commit()
    set_now(client, at(MON, 10, 0))
    out = get(client)
    assert out["state"] == "RAN" and out["failed"] == [] and out["pending"] == ["CA"]
    set_now(client, at(MON, 10, 30))
    out = get(client)
    assert out["state"] == "RAN" and out["failed"] == [] and out["pending"] == ["CA"]
    assert out["late"] == ["CA"]
    set_now(client, at(MON, 16, 0))
    out = get(client)
    assert out["pending"] == [] and [f["market"] for f in out["failed"]] == ["CA"]


def test_partial_run_lists_failed_market(client):
    with db(client) as s:
        scan_rows(s, MON, "US", ["AAA"])
        event(s, MON, 9, 50, "SCAN", "Morning scan: 1 stocks in play (US 1), from IBKR")
        event(s, MON, 9, 50, "DATA", unavailable_text("CA", "ibkr: down; yahoo: no results"))
        s.commit()
    set_now(client, at(MON, 11, 0))
    out = get(client)
    assert out["state"] == "RAN"
    assert out["failed"] == [{"market": "CA", "reason": "IBKR failed, and Yahoo returned no stocks.",
                              "retryable": True, "hint": None, "open": True}]


def test_failed_when_every_market_unavailable(client):
    with db(client) as s:
        event(s, MON, 9, 50, "DATA", unavailable_text("US", "ibkr: down"))
        event(s, MON, 9, 50, "DATA", unavailable_text("CA", "ibkr: down"))
        s.commit()
    set_now(client, at(MON, 9, 55))
    out = get(client)
    assert out["state"] == "FAILED" and out["picks"] == []
    assert {f["market"] for f in out["failed"]} == {"US", "CA"}


def tagged_setup(client):
    with db(client) as s:
        a, b, _c = scan_rows(s, MON, "US", ["AAA", "BBB", "CCC"])
        event(s, MON, 9, 50, "SCAN", "Morning scan: 2 stocks in play (US 2), from IBKR")
        acc = s.get(Account, 1)
        acc.scan_markets = ["US"]
        sid = s.scalar(select(AccountStrategy.strategy_id).where(AccountStrategy.account_id == 1))
        name = s.get(Strategy, sid).name
        s.add(Signal(run_date=MON, strategy_id=sid, symbol_id=a.id, side="BUY",
                     close=Decimal(10), rank_score=1.0, status="NEW"))
        s.add(Position(account_id=1, symbol_id=b.id, shares=Decimal(5),
                       avg_cost=Decimal(10), status="OPEN", opened_on=MON))
        s.commit()
        return name


def test_today_tags_pending_before_run_and_resolved_after(client):
    name = tagged_setup(client)
    set_now(client, at(MON, 11, 0))
    out = get(client)
    assert [p["today"] for p in out["picks"]] == ["PENDING", "PENDING"]
    with db(client) as s:
        s.add(Run(market_date=MON, started_at=utc("17:00", MON), status="OK"))
        s.commit()
    set_now(client, at(MON, 18, 0))
    out = get(client)
    assert [(p["ticker"], p["today"], p["strategies"]) for p in out["picks"]] == [
        ("AAA", "BUY", [name]), ("BBB", "HOLDING", [])]
    assert out["buy_signals"] == 1


def test_none_tag_for_picks_without_signal_or_holding(client):
    with db(client) as s:
        scan_rows(s, MON, "US", ["AAA"])
        event(s, MON, 9, 50, "SCAN", "x")
        s.add(Run(market_date=MON, started_at=utc("17:00", MON), status="PARTIAL"))
        s.commit()
    set_now(client, at(MON, 18, 0))
    out = get(client)
    assert out["picks"][0]["today"] == "NONE" and out["buy_signals"] == 0


def test_history_newest_first(client):
    with db(client) as s:
        scan_rows(s, FRI, "US", ["AAA"])
        event(s, FRI, 9, 50, "SCAN", "x")
        event(s, MON, 9, 50, "DATA", unavailable_text("US", "ibkr: down"))
        event(s, MON, 9, 50, "DATA", unavailable_text("CA", "ibkr: down"))
        s.commit()
    set_now(client, at(MON, 11, 0))
    hist = get(client, "/api/accounts/1/scans")
    assert [h["date"] for h in hist] == ["2026-11-23", "2026-11-20"]
    assert hist[0]["state"] == "FAILED" and hist[0]["count"] == 0
    assert hist[0]["failed"][0]["reason"] == "IBKR failed."
    assert hist[1]["state"] == "RAN" and hist[1]["count"] == 1 and hist[1]["sources"] == ["ibkr"]


def test_history_empty_when_scan_off(client):
    with db(client) as s:
        s.get(Account, 1).scan_on = False
        s.commit()
    assert get(client, "/api/accounts/1/scans") == []


def test_unknown_and_replay_accounts_are_404(client):
    with db(client) as s:
        rid = create_account(s, "R", kind="REPLAY").id
        s.commit()
    for acc in (999, rid):
        assert client.get(f"/api/accounts/{acc}/scan").status_code == 404
        assert client.get(f"/api/accounts/{acc}/scans").status_code == 404


def test_retry_busy_when_day_lock_held(client):
    set_now(client, at(MON, 10, 0))
    assert DAY_LOCK.acquire()
    try:
        r = client.post("/api/scans/retry")
    finally:
        DAY_LOCK.release()
    assert r.status_code == 202
    assert r.json() == {"busy": True, "message": "The app is catching up and will scan as "
                                                  "soon as it's free."}
    with db(client) as s:
        assert s.scalar(select(DayScan.id)) is None


def test_retry_422_when_no_market_is_open(client):
    set_now(client, at(MON, 8, 0))
    assert client.post("/api/scans/retry").status_code == 422
    set_now(client, at(MON, 16, 30))
    assert client.post("/api/scans/retry").status_code == 422
    set_now(client, at(SAT, 10, 0))
    assert client.post("/api/scans/retry").status_code == 422
    assert not DAY_LOCK.locked()


def test_retry_runs_the_missing_markets_in_the_background(client):
    src = FakeIntraday(hits={"US": [hit("AAA"), hit("BBB")], "CA": [hit("DDD", "CAD", "TSX")]})
    client.app.state.intraday_sources = [src]
    with db(client) as s:
        scan_rows(s, MON, "CA", ["EEE"])  # CA already scanned: only US is retried
        s.commit()
    set_now(client, at(MON, 10, 0))
    r = client.post("/api/scans/retry")
    assert r.status_code == 202, r.text
    for t in threading.enumerate():
        if t.name == "scan-retry":
            t.join(10)
    assert src.scans == ["US"] and not DAY_LOCK.locked()
    with db(client) as s:
        assert {x.market for x in s.scalars(select(DayScan))} == {"US", "CA"}
        assert s.scalar(select(DayEvent.id).where(DayEvent.kind == "SCAN")) is not None
    assert get(client)["state"] == "RAN"


def scan_notices(client, when):
    from invstr.services.notifications import notifications_for
    with db(client) as s:
        return [n for n in notifications_for(s, when) if n["key"].startswith("scan:")]


def test_notification_for_a_failed_scan_has_try_again_while_open(client):
    with db(client) as s:
        event(s, MON, 9, 45, "DATA", unavailable_text("US", "no data"))
        s.commit()
    [n] = scan_notices(client, at(MON, 10, 0))
    assert n["key"] == "scan:2026-11-23:US"
    assert n["tone"] == "warn" and n["title"] == "US morning scan didn't run today"
    assert n["detail"] == ("No data. Accounts that use the scan buy from their "
                           "watchlists only for the US today.")
    assert n["actions"] == [{"kind": "scan", "label": "Try again"}]


def test_notification_has_no_action_after_the_close(client):
    with db(client) as s:
        event(s, MON, 9, 45, "DATA", unavailable_text("US", "no data"))
        s.commit()
    [n] = scan_notices(client, at(MON, 17, 0))
    assert n["actions"] == []


def test_notification_for_a_scan_that_never_ran_waits_for_the_close(client):
    assert scan_notices(client, at(MON, 10, 29)) == []
    assert scan_notices(client, at(MON, 10, 30)) == []  # late, but the app can still scan
    assert scan_notices(client, at(MON, 15, 59)) == []
    [n] = scan_notices(client, at(MON, 16, 0))
    assert n["key"] == "scan:2026-11-23:CA,US"
    assert n["detail"].startswith("It hadn't run by 10:30")
    assert n["actions"] == [] and n["at"] is None and n["day"] == "2026-11-23"


def test_a_failed_scan_notification_carries_its_event_time(client):
    with db(client) as s:
        event(s, MON, 9, 45, "DATA", unavailable_text("US", "no data"))
        s.commit()
    [n] = scan_notices(client, at(MON, 10, 0))
    assert n["at"] == "2026-11-23T14:45:00+00:00" and n["day"] is None


def test_no_notification_when_the_scan_ran_or_is_not_needed(client):
    with db(client) as s:
        scan_rows(s, MON, "US", ["AAA"])
        scan_rows(s, MON, "CA", ["BBB"], source="ibkr")
        s.commit()
    assert scan_notices(client, at(MON, 11, 0)) == []
    with db(client) as s:
        s.get(Account, 1).scan_on = False
        s.commit()
    assert scan_notices(client, at(MON, 11, 0)) == []


def test_one_market_holiday_lists_only_the_open_market(client):
    thanksgiving = date(2026, 11, 26)
    set_now(client, at(thanksgiving, 9, 0))
    out = get(client, date=thanksgiving.isoformat())
    assert out["state"] == "WAITING" and out["markets"] == ["CA"]
    assert get(client, date=MON.isoformat())["markets"] == ["US", "CA"]


def test_retrying_is_true_while_the_retry_thread_runs(client):
    assert get(client)["retrying"] is False
    gate = threading.Event()
    t = threading.Thread(target=gate.wait, daemon=True)
    t.start()
    client.app.state.scan_thread = t
    assert get(client)["retrying"] is True
    gate.set()
    t.join(5)
    assert get(client)["retrying"] is False


def test_failed_entries_say_whether_the_market_is_open(client):
    with db(client) as s:
        event(s, MON, 9, 45, "DATA", unavailable_text("US", "no data"))
        s.commit()
    set_now(client, at(MON, 10, 0))
    out = get(client)
    assert [(f["market"], f["open"]) for f in out["failed"]] == [("US", True)]
    set_now(client, at(MON, 17, 0))
    assert [(f["market"], f["open"]) for f in get(client)["failed"] if f["market"] == "US"] == [
        ("US", False)]


def test_retry_records_its_markets_in_the_loops_progress(client):
    from invstr.day.live import load_progress
    src = FakeIntraday(hits={"US": [hit("AAA")], "CA": [hit("DDD", "CAD", "TSX")]})
    client.app.state.intraday_sources = [src]
    set_now(client, at(MON, 10, 0))
    assert client.post("/api/scans/retry").status_code == 202
    for t in threading.enumerate():
        if t.name == "scan-retry":
            t.join(10)
    with db(client) as s:
        assert set(load_progress(s, MON).scanned) == {"US", "CA"}


def test_retry_rechecks_markets_inside_the_lock(client):
    src = FakeIntraday(hits={"US": [hit("AAA")], "CA": [hit("DDD", "CAD", "TSX")]})
    client.app.state.intraday_sources = [src]
    set_now(client, at(MON, 10, 0))
    orig = threading.Thread.start

    def start(self):
        # A live tick scans US between the route's check and the thread's work.
        if self.name == "scan-retry":
            with db(client) as s:
                scan_rows(s, MON, "US", ["EEE"])
                s.commit()
        return orig(self)

    threading.Thread.start = start
    try:
        assert client.post("/api/scans/retry").status_code == 202
    finally:
        threading.Thread.start = orig
    for t in threading.enumerate():
        if t.name == "scan-retry":
            t.join(10)
    assert src.scans == ["CA"]


def test_picks_say_held_before_the_daily_run(client):
    tagged_setup(client)
    set_now(client, at(MON, 11, 0))
    out = get(client)
    assert [(p["ticker"], p["held"], p["today"]) for p in out["picks"]] == [
        ("AAA", False, "PENDING"), ("BBB", True, "PENDING")]


def test_history_rows_say_whether_the_daily_run_checked_them(client):
    with db(client) as s:
        scan_rows(s, MON, "US", ["AAA"])
        event(s, MON, 9, 50, "SCAN", "x")
        s.commit()
    set_now(client, at(MON, 11, 0))
    assert get(client, "/api/accounts/1/scans")[0]["checked"] is False
    with db(client) as s:
        s.add(Run(market_date=MON, started_at=utc("17:00", MON), status="OK"))
        s.commit()
    assert get(client, "/api/accounts/1/scans")[0]["checked"] is True


CA_NONE = "ibkr: no results; yahoo: no scanner for Canadian stocks"


@pytest.mark.parametrize("raw,plain", [
    ("ibkr: TimeoutError: timed out", "IBKR didn't answer in time."),
    ("ibkr: TimeoutError: ", "IBKR didn't answer in time."),
    ("ibkr: no results", "IBKR returned no stocks."),
    ("ibkr: ConnectionRefusedError: [Errno 61] refused", "IBKR isn't connected."),
    ("yahoo: no scanner for Canadian stocks", "Yahoo can't scan Canadian stocks."),
    ("yahoo: HTTPError: 500", "Yahoo failed."),
    ("ibkr: down", "IBKR failed."),
    ("no intraday sources", "No data source is set up for scanning."),
    ("no data", "No data."),
    ("ibkr: down; some odd fragment", "IBKR failed, and Some odd fragment."),
    ("ibkr: TimeoutError: ; yahoo: no scanner for Canadian stocks",
     "IBKR didn't answer in time, and Yahoo can't scan Canadian stocks."),
])
def test_plain_reason(raw, plain):
    from invstr.services.scan_view import plain_reason
    assert plain_reason(raw) == plain


def test_retry_info():
    from invstr.services.scan_view import CA_HINT, CA_HINT_NO_IBKR, retry_info
    assert retry_info("CA", CA_NONE) == {"retryable": False, "hint": CA_HINT}
    assert retry_info("CA", "yahoo: no scanner for Canadian stocks") == {
        "retryable": False, "hint": CA_HINT_NO_IBKR}
    assert CA_HINT_NO_IBKR == ("Yahoo can't scan Canadian stocks. Add IBKR as a data source for "
                               "Canadian scans, or turn Canada off in this account's scan settings.")
    assert retry_info("CA", "ibkr: TimeoutError: timed out; yahoo: no scanner for Canadian stocks"
                      ) == {"retryable": True, "hint": None}
    assert retry_info("CA", "ibkr: ConnectionRefusedError: x; yahoo: no scanner for Canadian "
                            "stocks")["retryable"] is True
    assert retry_info("US", "ibkr: no results; yahoo: no results")["retryable"] is True


def test_ibkr_scan_timeout_has_a_message(monkeypatch):
    import asyncio

    from invstr.data.types import SourceUnavailable
    from invstr.day import ibkr_intraday
    from invstr.day.ibkr_intraday import IbkrIntraday
    monkeypatch.setattr(ibkr_intraday, "REQUEST_TIMEOUT", 0.01)

    class IB:
        def reqMarketDataType(self, _): pass

        async def reqScannerDataAsync(self, _):
            await asyncio.sleep(1)

    def run(self, work):
        try:
            return asyncio.run(work(IB()))
        except Exception as e:
            raise SourceUnavailable(f"ibkr: {type(e).__name__}: {e}") from e

    monkeypatch.setattr(IbkrIntraday, "_run", run)
    with pytest.raises(SourceUnavailable, match="ibkr: TimeoutError: timed out"):
        IbkrIntraday("h", 1, 21).scan("US", 5)


def test_strip_failure_is_plain_and_not_retryable_for_canada(client):
    with db(client) as s:
        scan_rows(s, MON, "US", ["AAA"])
        event(s, MON, 9, 50, "SCAN", "x")
        event(s, MON, 9, 50, "DATA", unavailable_text("CA", CA_NONE))
        s.commit()
    set_now(client, at(MON, 11, 0))
    [f] = get(client)["failed"]
    assert f["reason"] == "IBKR returned no stocks, and Yahoo can't scan Canadian stocks."
    assert f["retryable"] is False and "Canadian market-data subscription" in f["hint"]


def test_notification_partial_names_market_and_hint_without_retry(client):
    with db(client) as s:
        scan_rows(s, MON, "US", ["AAA"])
        event(s, MON, 9, 50, "DATA", unavailable_text("CA", CA_NONE))
        s.commit()
    [n] = scan_notices(client, at(MON, 11, 0))
    assert n["title"] == "Canada's morning scan didn't run today"
    assert n["actions"] == []
    assert n["detail"].startswith("IBKR returned no stocks, and Yahoo can't scan Canadian stocks. "
                                  "IBKR's scanner returned nothing for TSX stocks")
    assert n["detail"].endswith("watchlists only for Canada today.")


def test_notification_timeout_is_retryable_and_all_failed_keeps_generic_title(client):
    with db(client) as s:
        event(s, MON, 9, 50, "DATA", unavailable_text("US", "ibkr: TimeoutError: timed out"))
        event(s, MON, 9, 50, "DATA", unavailable_text(
            "CA", "ibkr: TimeoutError: timed out; yahoo: no scanner for Canadian stocks"))
        s.commit()
    [n] = scan_notices(client, at(MON, 10, 0))
    assert n["title"] == "Morning scan didn't run today"
    assert n["actions"] == [{"kind": "scan", "label": "Try again"}]
    assert n["detail"].endswith("watchlists only today.")


def test_picks_carry_prices_currency_and_names(client):
    from invstr.day.data import MinuteBar, store_minutes
    from invstr.models import Bar
    with db(client) as s:
        a, b, c = scan_rows(s, MON, "US", ["AAA", "BBB"]) + scan_rows(s, MON, "CA", ["DDD"])
        a.name = "Alpha Inc."
        b.name = ""
        t0 = utc("9:40", MON)
        store_minutes(s, a.id, [MinuteBar(t0, 10, 11, 9, 10.5, 100),
                                MinuteBar(t0.replace(minute=45), 10, 11, 9, 10.75, 100)], "ibkr")
        store_minutes(s, b.id, [MinuteBar(utc("9:41", MON), 20, 21, 19, 20.5, 100)], "ibkr")
        s.add(Bar(symbol_id=b.id, date=FRI, open=1, high=1, low=1, close=19.0, adj_close=19.0,
                  volume=1, source="x"))
        s.add(Bar(symbol_id=c.id, date=FRI, open=1, high=1, low=1, close=30.0, adj_close=29.0,
                  volume=1, source="x"))
        # a minute bar from another day must not count as today's price
        store_minutes(s, c.id, [MinuteBar(utc("9:40", FRI), 1, 1, 1, 99, 1)], "ibkr")
        s.commit()
    set_now(client, at(MON, 11, 0))
    out = get(client)
    by = {p["ticker"]: p for p in out["picks"]}
    assert Decimal(by["AAA"]["price"]) == Decimal("10.75") and by["AAA"]["price_kind"] == "minute"
    assert by["AAA"]["price_at"].startswith("2026-11-23T14:45:00")
    assert by["AAA"]["currency"] == "USD" and by["AAA"]["name"] == "Alpha Inc."
    assert Decimal(by["BBB"]["price"]) == Decimal("20.5") and by["BBB"]["price_kind"] == "minute"
    assert by["BBB"]["name"] == ""
    assert Decimal(by["DDD"]["price"]) == Decimal(30) and by["DDD"]["price_kind"] == "close"
    assert by["DDD"]["price_at"] is None and by["DDD"]["currency"] == "CAD"
    assert out["prices_as_of"].startswith("2026-11-23T14:45:00")
    # change against the previous daily close: AAA has none, BBB 19.0 -> 20.5, DDD only a close
    assert by["AAA"]["change_pct"] is None and by["AAA"]["prev_close"] is None
    assert by["BBB"]["prev_close"] == "19.0000" and by["BBB"]["change_pct"] == 7.89
    assert by["DDD"]["change_pct"] is None


def test_pick_without_any_price_and_no_prices_as_of(client):
    with db(client) as s:
        scan_rows(s, MON, "US", ["AAA"])
        s.commit()
    set_now(client, at(MON, 11, 0))
    out = get(client)
    p = out["picks"][0]
    assert p["price"] is None and p["price_kind"] is None and p["price_at"] is None
    assert out["prices_as_of"] is None


def test_scan_view_falling_group(client):
    with db(client) as s:
        scan_rows(s, MON, "US", ["AAA", "BBB"])
        down = scan_rows(s, MON, "US", ["ZZZ"])
        s.execute(DayScan.__table__.update().where(DayScan.symbol_id == down[0].id)
                  .values(side="DOWN"))
        event(s, MON, 9, 50, "SCAN", "x")
        s.commit()
    set_now(client, at(MON, 11, 0))
    out = get(client)
    assert out["state"] == "RAN"
    assert [(p["side"], p["ticker"]) for p in out["picks"]] == [
        ("UP", "AAA"), ("UP", "BBB"), ("DOWN", "ZZZ")]
    assert out["groups"] == [{"side": "UP", "label": "Rising", "count": 2},
                             {"side": "DOWN", "label": "Falling", "count": 1}]


def test_history_rows_carry_groups(client):
    with db(client) as s:
        scan_rows(s, MON, "US", ["AAA", "BBB"])
        down = scan_rows(s, MON, "US", ["ZZZ"])
        s.execute(DayScan.__table__.update().where(DayScan.symbol_id == down[0].id)
                  .values(side="DOWN"))
        event(s, MON, 9, 50, "SCAN", "x")
        s.commit()
    set_now(client, at(MON, 11, 0))
    row = get(client, "/api/accounts/1/scans")[0]
    assert row["count"] == 3
    assert row["groups"] == [{"side": "UP", "label": "Rising", "count": 2},
                             {"side": "DOWN", "label": "Falling", "count": 1}]


def test_retry_works_with_losers_only_rows(client):
    src = FakeIntraday(hits={"US": [hit("AAA")], "CA": [hit("DDD", "CAD", "TSX")]},
                       down_hits={"US": [hit("ZZZ")], "CA": [hit("YYY", "CAD", "TSX")]})
    client.app.state.intraday_sources = [src]
    with db(client) as s:
        down = scan_rows(s, MON, "US", ["ZZZ"])
        s.execute(DayScan.__table__.update().where(DayScan.symbol_id == down[0].id)
                  .values(side="DOWN"))
        s.commit()
    set_now(client, at(MON, 10, 0))
    assert client.post("/api/scans/retry").status_code == 202
    for t in threading.enumerate():
        if t.name == "scan-retry":
            t.join(10)
    assert "US" in src.scans  # the failed gainers scan was retried
