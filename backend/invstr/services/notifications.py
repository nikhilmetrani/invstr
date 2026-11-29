"""Notifications: problems with the daily runs, as grouped, actionable items.

They are computed from the runs every time (never stored), so a fixed problem disappears
by itself. Each item has a key built from its content, so a changed problem is a new item."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.calendar import TORONTO, latest_completed_session, run_days
from invstr.day.scan import needed_markets
from invstr.engine.daily_run import RUN_LOCK, days_to_run, margin_call_issues, run_issues
from invstr.models import Account, Position, Run, SettingKV, Symbol
from invstr.services.scan_view import failed_markets_today
from invstr.services.status import PROBLEM_RUN_DAYS, latest_runs, recording_since

_TONE_ORDER = {"bad": 0, "warn": 1, "info": 2}
DISMISSED_KEY = "dismissed_notifications"
STUCK_DAYS = 3
MAX_HOLDER_LINKS = 3


def _day(d: date) -> str:
    return f"{d.day} {d:%b}"


def _span(first: date, last: date) -> str:
    if first == last:
        return _day(first)
    if (first.year, first.month) == (last.year, last.month):
        return f"{first.day}–{_day(last)}"
    return f"{_day(first)}–{_day(last)}"


def _iso(ts: datetime | None) -> str | None:
    """A stored naive-UTC timestamp as ISO UTC, or None."""
    return None if ts is None else ts.replace(tzinfo=UTC).isoformat()


def _run_at(r: Run | None) -> str | None:
    return None if r is None else _iso(r.finished_at or r.started_at)


def _item(key, tone, title, detail, actions=(), tickers=(), *, at=None, day=None) -> dict:
    """`at`: when it happened (ISO UTC) or None; `day`: the day it is about (YYYY-MM-DD)
    when there is no time of day, else None."""
    return {"key": key, "tone": tone, "title": title, "detail": detail,
            "tickers": list(tickers), "actions": list(actions), "at": at, "day": day}


def _run_action(label: str) -> dict:
    return {"kind": "run", "label": label}


def _missed(window, runs, latest, since, retriable, running) -> list[tuple[date, dict]]:
    missed = [d for d in window
              if d not in runs and since is not None and d >= since
              and (bool(runs) or d == latest)
              and not (running and d in retriable)]
    groups: list[list[date]] = []
    for d in missed:
        if groups and window.index(d) == window.index(groups[-1][-1]) + 1:
            groups[-1].append(d)
        else:
            groups.append([d])
    out = []
    for g in groups:
        first, last = g[0], g[-1]
        n = len(g)
        days = "1 market day was" if n == 1 else f"{n} market days were"
        actions = [_run_action("Catch up now")] if all(d in retriable for d in g) else []
        out.append((last, _item(
            f"missed:{first.isoformat()}:{last.isoformat()}", "bad",
            f"Prices weren't updated for {_span(first, last)}",
            f"{days} skipped while the app was off. Signals and stops for "
            f"{'that day' if n == 1 else 'those days'} haven't run.", actions,
            day=first.isoformat())))
    return out


def _missing_title(tickers: list[str], d: date) -> str:
    if len(tickers) <= 2:
        names = " and ".join(tickers)
    else:
        names = f"{tickers[0]}, {tickers[1]} and {len(tickers) - 2} more"
    return f"No price for {names} on {_day(d)}"


def _late(window, runs) -> list[tuple[date, dict]]:
    groups: list[list[date]] = []
    for i, d in enumerate(window):
        r = runs.get(d)
        if r is None or r.status == "FAILED" or not r.late:
            continue
        if groups and window.index(groups[-1][-1]) == i - 1:
            groups[-1].append(d)
        else:
            groups.append([d])
    out = []
    for g in groups:
        first, last = g[0], g[-1]
        title = (f"{_day(first)} was processed late" if first == last
                 else f"{_span(first, last)} were processed late")
        out.append((last, _item(f"late:{first.isoformat()}:{last.isoformat()}", "info",
                                title, "Nothing to do.", at=_run_at(runs[last]))))
    return out


def _stuck(window, runs) -> list[tuple[date, dict]]:
    """A ticker missing on the latest attempted day and on the run days before it, counted
    over all runs (not only the window) so the key stays stable as the streak grows."""
    attempted = [d for d in reversed(window) if d in runs]
    if not attempted:
        return []
    out = []
    history = run_days(min(runs), attempted[0])
    for ticker in sorted(set(runs[attempted[0]].missing_symbols or [])):
        streak = []
        for d in reversed(history):
            r = runs.get(d)
            if r is None or ticker not in (r.missing_symbols or []):
                break
            streak.append(d)
        if len(streak) >= STUCK_DAYS:
            out.append((attempted[0], _item(
                f"stuck:{ticker}:{streak[-1].isoformat()}", "warn",
                f"{ticker} has had no price for {len(streak)} days",
                "It may be delisted or renamed.",
                [{"kind": "link", "label": "Open watchlists", "to": "/watchlists"}],
                at=_run_at(runs[attempted[0]]))))
    return out


SCAN_PLACE = {"US": "the US", "CA": "Canada"}
SCAN_OWNER = {"US": "US", "CA": "Canada's"}


def _scan_item(failures: list[dict], today: date | None, needed: int | None = None) -> dict | None:
    """The morning scan didn't run for these markets today (`failures` from
    `scan_view.failed_markets_today`; `needed`: how many markets needed it, default all
    failed). Names the markets when only some failed; "Try again" only while one that is worth
    retrying is open; a failure's hint goes in the detail."""
    if not failures or today is None:
        return None
    markets = sorted(f["market"] for f in failures)
    partial = needed is not None and len(markets) < needed
    reasons = list(dict.fromkeys(f["reason"] if f["reason"].endswith(".") else f["reason"] + "."
                                 for f in failures))
    hints = list(dict.fromkeys(f["hint"] for f in failures if f.get("hint")))
    actions = ([{"kind": "scan", "label": "Try again"}]
               if any(f["open"] and f.get("retryable", True) for f in failures) else [])
    at = max((f["at"] for f in failures if f.get("at")), default=None)  # the DATA event's time
    title = (f"{' and '.join(SCAN_OWNER[m] for m in markets)} morning scan didn't run today"
             if partial else "Morning scan didn't run today")
    where = " and ".join(SCAN_PLACE[m] for m in markets) if partial else None
    tail = (f"Accounts that use the scan buy from their watchlists only for {where} today."
            if where else "Accounts that use the scan buy from their watchlists only today.")
    return _item(f"scan:{today.isoformat()}:{','.join(markets)}", "warn", title,
                 " ".join([*reasons, *hints, tail]), actions, at=at,
                 day=None if at else today.isoformat())


def build_notifications(runs: dict[date, Run], latest: date | None, since: date | None, *,
                        holders: dict[str, list[tuple[int, str, int, str]]],
                        retriable: set[date], running: bool = False,
                        scan_failures: list[dict] | None = None, today: date | None = None,
                        scan_needed: int | None = None) -> list[dict]:
    """Notifications for the last PROBLEM_RUN_DAYS run days up to `latest`.

    `since` is when recording started (earlier days are never "missed"; with no runs only
    `latest` can be). `holders` maps a ticker to (account id, name, symbol id, kind) of the real
    accounts holding it; `retriable` is the days the daily catch-up would run again now.
    While `running`, those days are being processed, so they are not "missed"."""
    scan = _scan_item(scan_failures or [], today, scan_needed)
    if latest is None:
        return [scan] if scan else []
    window = run_days(latest - timedelta(days=21), latest)[-PROBLEM_RUN_DAYS:]
    found = (_missed(window, runs, latest, since, retriable, running) + _stuck(window, runs)
             + _late(window, runs))
    for d in window:
        r = runs.get(d)
        if r is None:
            continue
        iso = d.isoformat()
        if r.status == "FAILED":
            found.append((d, _item(
                f"failed:{iso}", "bad", f"Couldn't update prices for {_day(d)}",
                r.message or "The price update stopped with an error.",
                [_run_action("Retry now")] if d in retriable else [], at=_run_at(r))))
            continue
        missing = sorted(set(r.missing_symbols or []))
        if missing:
            retry = d in retriable
            found.append((d, _item(
                f"missing:{iso}:{','.join(missing)}", "warn", _missing_title(missing, d),
                "Those stocks weren't checked for signals or stops that day."
                + (" It retries on its own." if retry else ""),
                [_run_action("Retry now")] if retry else [], missing, at=_run_at(r))))
        fx_date, changed = run_issues(r.message)
        if fx_date is not None:
            found.append((d, _item(
                f"fx:{iso}", "warn", f"The USD/CAD rate is from {_day(fx_date)}",
                "Trades that day used that rate.",
                [_run_action("Retry now")] if d in retriable else [], at=_run_at(r))))
        for ticker in changed:
            links = [{"kind": "link", "label": f"Open {ticker} in {name}",
                      "to": (f"/a/{account_id}#holding-{symbol_id}" if kind == "INVESTING"
                             else f"/a/{account_id}")}
                     for account_id, name, symbol_id, kind
                     in sorted(holders.get(ticker, []))[:MAX_HOLDER_LINKS]]
            found.append((d, _item(
                f"history:{iso}:{ticker}", "warn", f"{ticker}'s price history changed",
                f"Past prices were revised (often a split). Check that your {ticker} "
                "shares and stop still look right.", links, at=_run_at(r))))
        for ticker, name in margin_call_issues(r.message):
            links = [{"kind": "link", "label": f"Open {ticker} in {name}",
                      "to": f"/a/{account_id}#holding-{symbol_id}"}
                     for account_id, holder, symbol_id, _ in sorted(holders.get(ticker, []))
                     if holder == name][:1]
            found.append((d, _item(
                f"margin:{iso}:{ticker}", "warn", f"Margin call on {ticker}",
                f"The {ticker} short in {name} was worth its collateral at the close, so all "
                "its shares are covered at the next open.", links, [ticker], at=_run_at(r))))
    found.sort(key=lambda x: (_TONE_ORDER[x[1]["tone"]], -x[0].toordinal()))
    items = [item for _, item in found]
    if scan:
        at = sum(1 for i in items if _TONE_ORDER[i["tone"]] <= _TONE_ORDER["warn"])
        items.insert(at, scan)
    return items


def holders_by_ticker(s: Session) -> dict[str, list[tuple[int, str, int, str]]]:
    """Open positions in real (non-REPLAY) accounts:
    ticker -> [(account id, name, symbol id, account kind)]."""
    out: dict[str, list[tuple[int, str, int, str]]] = {}
    rows = s.execute(
        select(Symbol.ticker, Account.id, Account.name, Symbol.id, Account.kind)
        .join(Position, Position.symbol_id == Symbol.id)
        .join(Account, Account.id == Position.account_id)
        .where(Position.status == "OPEN", Account.kind != "REPLAY")
        .order_by(Account.id))
    for ticker, account_id, name, symbol_id, kind in rows:
        entry = (account_id, name, symbol_id, kind)
        if entry not in out.setdefault(ticker, []):
            out[ticker].append(entry)
    return out


def notifications_for(s: Session, now: datetime) -> list[dict]:
    runs = latest_runs(s)
    return build_notifications(
        runs, latest_completed_session(now), recording_since(s, runs),
        holders=holders_by_ticker(s), retriable=set(days_to_run(s, now)),
        running=RUN_LOCK.locked(), scan_failures=failed_markets_today(s, now),
        today=now.astimezone(TORONTO).date(),
        scan_needed=len(needed_markets(s, now.astimezone(TORONTO).date())))


def _stored_dismissed(s: Session) -> list[str]:
    row = s.get(SettingKV, DISMISSED_KEY)
    try:
        keys = json.loads(row.value) if row is not None else []
    except ValueError:
        return []
    return [k for k in keys if isinstance(k, str)] if isinstance(keys, list) else []


def _split(active: list[dict], dismissed: list[str]) -> dict:
    return {"notifications": [n for n in active if n["key"] not in dismissed],
            "dismissed": [n for n in active if n["key"] in dismissed]}


def notification_lists(s: Session, now: datetime) -> dict:
    """`{"notifications": active and not dismissed, "dismissed": active and dismissed}`."""
    return _split(notifications_for(s, now), _stored_dismissed(s))


def set_dismissed(s: Session, now: datetime, keys: list[str], *, dismiss: bool) -> dict:
    """Dismiss or restore `keys`, then store only the dismissed keys that are still active
    (so the list can't grow with fixed problems). Caller commits."""
    active = notifications_for(s, now)
    live = {n["key"] for n in active}
    stored = set(_stored_dismissed(s))
    stored = stored | set(keys) if dismiss else stored - set(keys)
    stored &= live
    value = json.dumps(sorted(stored))
    row = s.get(SettingKV, DISMISSED_KEY)
    if row is None:
        s.add(SettingKV(key=DISMISSED_KEY, value=value))
    else:
        row.value = value
    return _split(active, stored)
