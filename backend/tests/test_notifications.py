from datetime import date, datetime

from invstr.calendar import run_days
from invstr.engine.daily_run import HISTORY_CHANGED, STALE_FX
from invstr.models import Account, CashEntry, Run
from invstr.services.notifications import build_notifications
from invstr.services.status import recording_since

LATEST = date(2026, 11, 20)  # Friday
MON, TUE, WED, THU, FRI = (date(2026, 11, d) for d in (16, 17, 18, 19, 20))


def run(d, status="OK", *, late=False, missing=(), message=""):
    return Run(market_date=d, started_at=datetime(2026, 11, 20), status=status, late=late,
               missing_symbols=list(missing), message=message)


def build(runs=None, since=MON, retriable=(), holders=None, latest=LATEST, running=False):
    return build_notifications({r.market_date: r for r in runs or []}, latest, since,
                               holders=holders or {}, retriable=set(retriable), running=running)


def test_missed_days_group_into_one_item():
    [n] = build([run(date(2026, 11, 13))], since=date(2026, 11, 13),
                retriable=[MON, TUE, WED, THU, FRI])
    assert n["key"] == "missed:2026-11-16:2026-11-20"
    assert n["tone"] == "bad"
    assert n["title"] == "Prices weren't updated for 16–20 Nov"
    assert n["detail"].startswith("5 market days were skipped")
    assert n["actions"] == [{"kind": "run", "label": "Catch up now"}]


def test_missed_gap_split_by_a_run():
    items = build([run(WED)], since=MON)
    assert [i["key"] for i in items] == ["missed:2026-11-19:2026-11-20",
                                         "missed:2026-11-16:2026-11-17"]
    assert items[0]["title"] == "Prices weren't updated for 19–20 Nov"
    runs = [run(MON), run(TUE), run(WED), run(FRI)]
    [one] = build(runs, since=MON)
    assert one["title"] == "Prices weren't updated for 19 Nov"
    assert one["detail"].startswith("1 market day was skipped")


def test_days_before_since_never_missed():
    [n] = build([run(WED)], since=THU)
    assert n["title"] == "Prices weren't updated for 19–20 Nov"


def test_no_runs_only_latest_session_missed():
    [n] = build(since=date(2024, 10, 23))
    assert n["key"] == "missed:2026-11-20:2026-11-20"
    assert build(since=None) == []


def test_missed_across_months():
    n = build_notifications({}, date(2026, 12, 2), None, holders={}, retriable=set())
    assert n == []
    runs = {date(2026, 12, 3): run(date(2026, 12, 3))}
    [n] = build_notifications(runs, date(2026, 12, 3), date(2026, 11, 30), holders={},
                              retriable=set())
    assert n["title"] == "Prices weren't updated for 30 Nov–2 Dec"


def test_missed_without_retry_has_no_action():
    [n] = build([run(date(2026, 11, 13))], since=date(2026, 11, 13), retriable=[MON])
    assert n["actions"] == []


def test_failed_run():
    runs = [run(MON), run(TUE), run(WED), run(THU, "FAILED", message="ConnectionError: boom"),
            run(FRI)]
    [n] = build(runs, retriable=[THU])
    assert n["key"] == "failed:2026-11-19"
    assert n["title"] == "Couldn't update prices for 19 Nov"
    assert n["detail"] == "ConnectionError: boom"
    assert n["actions"] == [{"kind": "run", "label": "Retry now"}]
    [n] = build(runs)
    assert n["actions"] == []


def test_missing_prices():
    full = [run(d) for d in (MON, TUE, WED, THU)]
    r = run(FRI, "PARTIAL", missing=["NVDA", "ANT", "QQQ", "X"], message="missing bars: x")
    [n] = build(full + [r], retriable=[FRI])
    assert n["key"] == "missing:2026-11-20:ANT,NVDA,QQQ,X"
    assert n["tone"] == "warn"
    assert n["title"] == "No price for ANT, NVDA and 2 more on 20 Nov"
    assert n["tickers"] == ["ANT", "NVDA", "QQQ", "X"]
    assert n["detail"] == ("Those stocks weren't checked for signals or stops that day. "
                           "It retries on its own.")
    assert n["actions"] == [{"kind": "run", "label": "Retry now"}]
    [n] = build(full + [r])
    assert n["actions"] == []
    assert n["detail"] == "Those stocks weren't checked for signals or stops that day."
    for tickers, title in ((["ANT"], "No price for ANT on 20 Nov"),
                           (["NVDA", "ANT"], "No price for ANT and NVDA on 20 Nov")):
        [n] = build(full + [run(FRI, "PARTIAL", missing=tickers)])
        assert n["title"] == title


def test_stuck_ticker():
    base = [run(MON), run(TUE)]
    three = base + [run(d, "PARTIAL", missing=["ANT"]) for d in (WED, THU, FRI)]
    items = build(three)
    stuck = [i for i in items if i["key"].startswith("stuck")]
    assert [i["key"] for i in stuck] == ["stuck:ANT:2026-11-18"]
    assert stuck[0]["title"] == "ANT has had no price for 3 days"
    assert stuck[0]["detail"] == "It may be delisted or renamed."
    assert stuck[0]["actions"] == [{"kind": "link", "label": "Open watchlists",
                                    "to": "/watchlists"}]
    two = base + [run(WED), run(THU, "PARTIAL", missing=["ANT"]),
                  run(FRI, "PARTIAL", missing=["ANT"])]
    assert not [i for i in build(two) if i["key"].startswith("stuck")]


def test_stale_fx_and_history_from_message():
    msg = f"{STALE_FX} 2026-11-18; {HISTORY_CHANGED.format('SHOP')}"
    runs = [run(d) for d in (MON, TUE, WED, THU)] + [run(FRI, "PARTIAL", message=msg)]
    items = build(runs, holders={"SHOP": [(1, "TFSA", 7, "INVESTING")]}, retriable=[FRI])
    by_key = {i["key"]: i for i in items}
    fx = by_key["fx:2026-11-20"]
    assert fx["title"] == "The USD/CAD rate is from 18 Nov"
    assert fx["detail"] == "Trades that day used that rate."
    assert fx["actions"] == [{"kind": "run", "label": "Retry now"}]
    h = by_key["history:2026-11-20:SHOP"]
    assert h["title"] == "SHOP's price history changed"
    assert h["actions"] == [{"kind": "link", "label": "Open SHOP in TFSA",
                             "to": "/a/1#holding-7"}]
    no_holders = {i["key"]: i for i in build(runs)}
    assert no_holders["history:2026-11-20:SHOP"]["actions"] == []
    assert no_holders["fx:2026-11-20"]["actions"] == []


def test_history_links_capped_at_three_by_account_id():
    msg = HISTORY_CHANGED.format("SHOP")
    runs = [run(d) for d in (MON, TUE, WED, THU)] + [run(FRI, "PARTIAL", message=msg)]
    holders = {"SHOP": [(5, "E", 1, "INVESTING"), (2, "B", 1, "INVESTING"),
                       (4, "D", 1, "INVESTING"), (1, "A", 1, "INVESTING")]}
    h = next(i for i in build(runs, holders=holders) if i["key"].startswith("history"))
    assert [a["label"] for a in h["actions"]] == [
        "Open SHOP in A", "Open SHOP in B", "Open SHOP in D"]


def test_auto_trade_notes_not_parsed_as_problems():
    runs = [run(d) for d in (MON, TUE, WED, THU)]
    runs.append(run(FRI, message="Bought 3 AAPL for Main; Sell of SHOP refused: no shares"))
    assert build(runs) == []


def test_late_run_info():
    runs = [run(d) for d in (MON, TUE, WED, THU)] + [run(FRI, late=True)]
    [n] = build(runs)
    assert n["key"] == "late:2026-11-20:2026-11-20"
    assert n["tone"] == "info"
    assert n["title"] == "20 Nov was processed late"
    assert n["detail"] == "Nothing to do."
    assert n["actions"] == []
    runs[-1] = run(FRI, "FAILED", late=True, message="boom")
    assert [i["key"] for i in build(runs)] == ["failed:2026-11-20"]


def test_failed_run_without_message_has_a_fallback_detail():
    runs = [run(d) for d in (MON, TUE, WED, THU)] + [run(FRI, "FAILED")]
    [n] = build(runs)
    assert n["detail"] == "The price update stopped with an error."


def test_order():
    runs = [run(MON, late=True), run(TUE, "PARTIAL", missing=["A"]), run(WED, late=True),
            run(THU, "PARTIAL", missing=["B"]), run(FRI, "FAILED", message="x")]
    keys = [i["key"] for i in build(runs)]
    assert keys == ["failed:2026-11-20", "missing:2026-11-19:B", "missing:2026-11-17:A",
                    "late:2026-11-18:2026-11-18", "late:2026-11-16:2026-11-16"]


def test_recording_since_ignores_replay_accounts(s):
    replay = Account(name="replay", kind="REPLAY")
    real = Account(name="Main")
    s.add_all([replay, real])
    s.flush()
    for acc, d in ((replay, date(2024, 1, 2)), (real, date(2026, 11, 22))):
        s.add(CashEntry(account_id=acc.id, date=d, currency="CAD", amount=1, kind="DEPOSIT"))
    s.flush()
    assert recording_since(s, {}) == date(2026, 11, 22)
    assert recording_since(s, {date(2026, 11, 18): None, date(2026, 11, 19): None}) == \
        date(2026, 11, 18)


def test_running_hides_missed_days_being_processed():
    kw = {"since": date(2026, 11, 13), "retriable": [MON, TUE, WED, THU, FRI]}
    assert [i["key"] for i in build([run(date(2026, 11, 13))], **kw)] == [
        "missed:2026-11-16:2026-11-20"]
    assert build([run(date(2026, 11, 13))], running=True, **kw) == []
    # a day the catch-up won't process is still missed
    [n] = build([run(date(2026, 11, 13))], running=True, since=date(2026, 11, 13),
                retriable=[THU, FRI])
    assert n["key"] == "missed:2026-11-16:2026-11-18"


def test_consecutive_late_days_group_into_one_item():
    runs = [run(MON), run(TUE, late=True), run(WED, late=True), run(THU, late=True), run(FRI)]
    [n] = build(runs)
    assert n["key"] == "late:2026-11-17:2026-11-19"
    assert n["title"] == "17–19 Nov were processed late"
    assert n["tone"] == "info" and n["detail"] == "Nothing to do." and n["actions"] == []
    runs = [run(MON, late=True), run(TUE, "FAILED", late=True, message="x"), run(WED, late=True),
            run(THU), run(FRI)]
    assert [i["key"] for i in build(runs)] == [
        "failed:2026-11-17", "late:2026-11-18:2026-11-18", "late:2026-11-16:2026-11-16"]


def test_stuck_streak_counts_past_the_window():
    days = run_days(date(2026, 11, 2), FRI)  # 15 run days, window is 10
    runs = [run(d, "PARTIAL", missing=["ANT"]) for d in days[1:]] + [run(days[0])]
    [n] = [i for i in build(runs, since=days[0]) if i["key"].startswith("stuck")]
    assert n["key"] == f"stuck:ANT:{days[1].isoformat()}"
    assert n["title"] == f"ANT has had no price for {len(days) - 1} days"


def test_day_account_holder_links_to_the_day_page():
    msg = HISTORY_CHANGED.format("SHOP")
    runs = [run(d) for d in (MON, TUE, WED, THU)] + [run(FRI, "PARTIAL", message=msg)]
    holders = {"SHOP": [(1, "TFSA", 7, "INVESTING"), (2, "Scalp", 7, "DAY")]}
    h = next(i for i in build(runs, holders=holders) if i["key"].startswith("history"))
    assert [(a["label"], a["to"]) for a in h["actions"]] == [
        ("Open SHOP in TFSA", "/a/1#holding-7"), ("Open SHOP in Scalp", "/a/2")]


def test_items_carry_when_they_happened():
    [missed] = build(since=date(2026, 11, 13), latest=LATEST)
    assert missed["at"] is None and missed["day"] == "2026-11-20"
    gap = build([run(date(2026, 11, 13))], since=date(2026, 11, 13))
    assert gap[0]["day"] == "2026-11-16" and gap[0]["at"] is None  # first day of the range

    failed = run(THU, "FAILED", message="boom")
    failed.finished_at = datetime(2026, 11, 20, 21, 5)
    [n] = [i for i in build([run(MON), run(TUE), run(WED), failed, run(FRI)], since=MON)
           if i["key"].startswith("failed:")]
    assert n["at"] == "2026-11-20T21:05:00+00:00" and n["day"] is None
    unfinished = run(THU, "FAILED")  # no finished_at: the start time
    [n] = [i for i in build([run(MON), run(TUE), run(WED), unfinished, run(FRI)], since=MON)
           if i["key"].startswith("failed:")]
    assert n["at"] == "2026-11-20T00:00:00+00:00"


def test_missing_and_late_items_use_their_runs_time():
    partial = run(FRI, "PARTIAL", missing=["ABC"], late=True)
    partial.finished_at = datetime(2026, 11, 21, 3, 30)
    items = build([run(MON), run(TUE), run(WED), run(THU), partial], since=MON)
    by = {i["key"].split(":")[0]: i for i in items}
    assert by["missing"]["at"] == "2026-11-21T03:30:00+00:00"
    assert by["late"]["at"] == "2026-11-21T03:30:00+00:00"


def test_run_day_margin_note_and_notification():
    from invstr.paper.margin import MARGIN_CALL_NOTE
    d = date(2026, 11, 23)
    msg = f"Bought 3 AAPL for Main; {MARGIN_CALL_NOTE.format(ticker='ABNB', account='TFSA')}"
    runs = [run(day) for day in run_days(date(2026, 11, 16), date(2026, 11, 20))]
    runs.append(run(d, message=msg))
    holders = {"ABNB": [(1, "Main", 9, "INVESTING"), (3, "TFSA", 7, "INVESTING")]}
    items = build(runs, holders=holders, latest=d)
    [m] = [i for i in items if i["key"].startswith("margin")]
    assert m["key"] == "margin:2026-11-23:ABNB"
    assert (m["tone"], m["title"]) == ("warn", "Margin call on ABNB")
    assert m["actions"] == [{"kind": "link", "label": "Open ABNB in TFSA",
                             "to": "/a/3#holding-7"}]
    assert m["tickers"] == ["ABNB"]
