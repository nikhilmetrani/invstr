"""What the morning scan did for an account on a day: state, picks with today's tags, history.

An account's picks are its own top N per market (`scan_symbols`' rule). The day's SCAN and
DATA events (written by `day.scan.run_scan`) tell when it ran and why a market failed."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.account_stocks import scanned_markets
from invstr.accounts import get_account
from invstr.calendar import TORONTO, exchange_open, session_close_ts, session_open_ts
from invstr.day.limits import day_bounds
from invstr.day.scan import (
    MARKET_CURRENCY,
    SOURCE_LABEL,
    UNAVAILABLE_TAIL,
    needed_markets,
    scanning_accounts,
    unavailable_prefix,
)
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
from invstr.services import quotes

NOT_RUN_AFTER = time(10, 30)
NOT_RUN_REASON = "It hadn't run by 10:30 (the app may have been off)"
HISTORY_DAYS = 30
SIDE_LABELS = {"UP": "Rising", "DOWN": "Falling"}
CA_HINT = ("IBKR's scanner returned nothing for TSX stocks — check the Canadian market-data "
           "subscription in IBKR (see docs/ibkr-market-data.md), or turn Canada off in this "
           "account's scan settings.")
CA_HINT_NO_IBKR = ("Yahoo can't scan Canadian stocks. Add IBKR as a data source for Canadian "
                   "scans, or turn Canada off in this account's scan settings.")
_PART = re.compile(r"^(ibkr|yahoo):\s*(.*)$", re.IGNORECASE | re.DOTALL)
_CONNECTION = ("connection", "connect", "refused", "oserror")


def _parts(raw: str) -> list[tuple[str | None, str]]:
    """The per-source errors of a stored reason: (source name or None, its message)."""
    out = []
    for part in raw.split(";"):
        part = part.strip()
        if not part:
            continue
        m = _PART.match(part)
        out.append((m.group(1).lower(), m.group(2).strip()) if m else (None, part))
    return out


def _is_timeout(msg: str) -> bool:
    low = msg.lower()
    return "timeouterror" in low or "timed out" in low or "in time" in low


def _no_results(msg: str) -> bool:
    return msg.lower() == "no results"


def _yahoo_cannot_scan_ca(src: str | None, msg: str) -> bool:
    return src == "yahoo" and "no scanner for canadian" in msg.lower()


def _sentence(src: str | None, msg: str) -> str:
    if src is None:
        if msg.lower() == "no intraday sources":
            return "No data source is set up for scanning"
        return msg[:1].upper() + msg[1:]
    name = SOURCE_LABEL.get(src, src.capitalize())
    if _is_timeout(msg):
        return f"{name} didn't answer in time"
    if _no_results(msg):
        return f"{name} returned no stocks"
    if _yahoo_cannot_scan_ca(src, msg):
        return "Yahoo can't scan Canadian stocks"
    if src == "ibkr" and any(w in msg.lower() for w in _CONNECTION):
        return "IBKR isn't connected"
    return f"{name} failed"


def plain_reason(raw: str) -> str:
    """A stored per-source error text ("ibkr: TimeoutError: timed out; yahoo: no scanner for
    Canadian stocks") as a sentence ("IBKR didn't answer in time, and Yahoo can't scan
    Canadian stocks.")."""
    sentences = list(dict.fromkeys(_sentence(src, msg) for src, msg in _parts(raw)))
    if not sentences:
        return raw
    text = ", and ".join(sentences)
    return text if text.endswith(".") else text + "."


def retry_info(market: str, raw: str) -> dict:
    """`retryable` and `hint` for a failed market: another try is pointless when the only
    sources that could scan it are known not to (Yahoo for Canada) and IBKR returned nothing
    or isn't configured; a timeout or a lost connection is transient."""
    parts = _parts(raw)
    ibkr = [msg for src, msg in parts if src == "ibkr"]
    stuck = (market == "CA" and any(_yahoo_cannot_scan_ca(src, msg) for src, msg in parts)
             and all(_no_results(msg) for msg in ibkr))
    hint = (CA_HINT if ibkr else CA_HINT_NO_IBKR) if stuck else None
    return {"retryable": not stuck, "hint": hint}


def _failure(market: str, raw: str, **extra) -> dict:
    return {"market": market, "reason": plain_reason(raw), **retry_info(market, raw), **extra}


def _open_markets(acc: Account, day: date) -> list[str]:
    return [m for m in ("US", "CA") if m in acc.scan_markets
            and exchange_open(MARKET_CURRENCY[m], day)]


def _session_on(market: str, day: date, now: datetime) -> bool:
    """Whether `market`'s session on `day` is on at `now` (aware); the one rule for offering
    a retry, in the strip and in the notification."""
    at = now.astimezone(UTC).replace(tzinfo=None)
    opens = session_open_ts(MARKET_CURRENCY[market], day)
    closes = session_close_ts(MARKET_CURRENCY[market], day)
    return bool(opens and closes and opens <= at < closes)


def _events(s: Session, day: date, kind: str) -> list[DayEvent]:
    start, end = day_bounds(day)
    return list(s.scalars(select(DayEvent).where(
        DayEvent.kind == kind, DayEvent.ts >= start, DayEvent.ts < end)
        .order_by(DayEvent.ts, DayEvent.id)))


def _failed_events(s: Session, day: date, markets: list[str]) -> dict[str, tuple[str, datetime]]:
    """Market -> (reason, time) of its latest 'unavailable' DATA event of `day`."""
    out: dict[str, tuple[str, datetime]] = {}
    for ev in _events(s, day, "DATA"):
        for m in markets:
            prefix = unavailable_prefix(m)
            if ev.text.startswith(prefix):
                out[m] = (ev.text[len(prefix):].removesuffix(UNAVAILABLE_TAIL), ev.ts)
    return out


def _failed_reasons(s: Session, day: date, markets: list[str]) -> dict[str, str]:
    """Market -> the reason in its latest 'unavailable' DATA event of `day`."""
    return {m: r for m, (r, _) in _failed_events(s, day, markets).items()}


def _past_deadline(day: date, now: datetime) -> bool:
    """Whether 10:30 Toronto of `day` has passed at `now` (aware)."""
    local = now.astimezone(TORONTO)
    return day < local.date() or (day == local.date() and local.time() >= NOT_RUN_AFTER)


def _is_late(market: str, day: date, now: datetime) -> bool:
    """Past the 10:30 deadline while the market's session is still on: the app can still scan."""
    return _past_deadline(day, now) and _session_on(market, day, now)


def _not_run(market: str, day: date, now: datetime) -> bool:
    """Past the deadline and the session is over: the scan can no longer happen today."""
    return _past_deadline(day, now) and not _session_on(market, day, now)


def _daily_run_done(s: Session, day: date) -> bool:
    latest = s.scalar(select(Run.status).where(Run.market_date == day)
                      .order_by(Run.started_at.desc(), Run.id.desc()).limit(1))
    return latest in ("OK", "PARTIAL")


def _tags(s: Session, acc: Account, day: date, picks: list[dict]) -> None:
    done = _daily_run_done(s, day)
    ids = [p["symbol_id"] for p in picks]
    buys: dict[int, list[str]] = {}
    held: set[int] = set()
    if ids:
        held = set(s.scalars(select(Position.symbol_id).where(
            Position.account_id == acc.id, Position.status == "OPEN",
            Position.symbol_id.in_(ids))))
    if done and ids:
        for sym_id, name in s.execute(
                select(Signal.symbol_id, Strategy.name)
                .join(Strategy, Strategy.id == Signal.strategy_id)
                .join(AccountStrategy, (AccountStrategy.strategy_id == Signal.strategy_id)
                      & (AccountStrategy.account_id == acc.id))
                .where(Signal.run_date == day, Signal.side == "BUY",
                       Signal.replay_id.is_(None), Signal.status != "SUPERSEDED",
                       Signal.symbol_id.in_(ids)).order_by(Strategy.name)):
            names = buys.setdefault(sym_id, [])
            if name not in names:
                names.append(name)
    for p in picks:
        p["held"] = p["symbol_id"] in held
        if not done:
            p["today"], p["strategies"] = "PENDING", []
        elif p["symbol_id"] in buys:
            p["today"], p["strategies"] = "BUY", buys[p["symbol_id"]]
        else:
            p["today"], p["strategies"] = ("HOLDING" if p["symbol_id"] in held else "NONE"), []


def _picks(s: Session, acc: Account, day: date, markets: list[str]) -> tuple[list[dict], list[str]]:
    picks: list[dict] = []
    sources: list[str] = []
    for m, side in ((m, side) for m in markets for side in ("UP", "DOWN")):
        rows = s.execute(
            select(DayScan, Symbol.ticker, Symbol.name, Symbol.currency, Symbol.exchange)
            .join(Symbol, Symbol.id == DayScan.symbol_id)
            .where(DayScan.date == day, DayScan.market == m, DayScan.side == side)
            .order_by(DayScan.rank, DayScan.id).limit(acc.scan_top_n)).all()
        for r, ticker, name, currency, exchange in rows:
            picks.append({"market": m, "side": side, "rank": r.rank, "symbol_id": r.symbol_id,
                          "ticker": ticker, "name": name or "", "currency": currency, "exchange": exchange or "",
                          "gap_pct": r.gap_pct, "rel_volume": r.rel_volume})
        for src in s.scalars(select(DayScan.source).where(
                DayScan.date == day, DayScan.market == m).distinct().order_by(DayScan.source)):
            if src not in sources:
                sources.append(src)
    _tags(s, acc, day, picks)
    return picks, sources


def _groups(picks: list[dict]) -> list[dict]:
    """The sides the picks fall in, Rising first: `[{side, label, count}]`."""
    return [{"side": side, "label": SIDE_LABELS[side],
             "count": sum(p["side"] == side for p in picks)}
            for side in ("UP", "DOWN") if any(p["side"] == side for p in picks)]


def _prices(s: Session, day: date, picks: list[dict], now: datetime) -> str | None:
    """Add `price`, `price_kind` ("minute" | "close" | None), `price_at`, `prev_close` and
    `change_pct` (against the previous daily close) to each pick, from stored data (see
    `quotes._stored`). Returns the latest minute's time (ISO UTC), or None."""
    got = quotes.stored_quotes(s, {p["symbol_id"] for p in picks}, day, now)
    for p in picks:
        p.update(got[p["symbol_id"]])
    ats = [p["price_at"] for p in picks if p["price_kind"] == "minute"]
    return max(ats) if ats else None


def _view(s: Session, acc: Account, day: date, now: datetime, retrying: bool = False) -> dict:
    out = {"retrying": retrying, "date": day.isoformat(), "state": "OFF", "scanned_at": None, "sources": [],
           "markets": list(acc.scan_markets), "top_n": acc.scan_top_n, "failed": [],
           "pending": [], "late": [], "picks": [], "groups": [], "buy_signals": 0, "prices_as_of": None}
    if not acc.scan_on:
        return out
    if acc.id not in {a.id for a in scanning_accounts(s)}:
        out["state"] = "IDLE"
        return out
    markets = _open_markets(acc, day)
    if not markets:
        out["state"] = "CLOSED"
        return out
    out["markets"] = markets
    picks, sources = _picks(s, acc, day, markets)
    out["prices_as_of"] = _prices(s, day, picks, now)
    with_rows = {p["market"] for p in picks if p["side"] == "UP"}
    reasons = _failed_reasons(s, day, markets)
    missing = [m for m in markets if m not in with_rows]
    failed = [_failure(m, reasons[m], open=_session_on(m, day, now))
              for m in missing if m in reasons]
    failed += [{"market": m, "reason": NOT_RUN_REASON, "retryable": True, "hint": None,
                "open": False}
               for m in missing if m not in reasons and _not_run(m, day, now)]
    failed_markets = {f["market"] for f in failed}
    late = [m for m in missing if m not in failed_markets and _is_late(m, day, now)]
    scans = _events(s, day, "SCAN")
    out.update(pending=[m for m in missing if m not in failed_markets], picks=picks, sources=sources, failed=failed,
               late=late, groups=_groups(picks), buy_signals=sum(p["today"] == "BUY" for p in picks))
    if scans:
        out["scanned_at"] = scans[-1].ts.replace(tzinfo=UTC).isoformat()
    if with_rows:
        out["state"] = "RAN"
    elif failed:
        out["state"] = "FAILED" if any(m in reasons for m in missing) else "NOT_RUN"
    elif late:
        out["state"] = "LATE"
    else:
        out["state"] = "WAITING"
    return out


def account_scan(s: Session, account_id: int, day: date, now: datetime,
                 retrying: bool = False) -> dict:
    """The scan for the account on `day`; `now` is aware; `retrying`: a retry thread runs."""
    return _view(s, get_account(s, account_id), day, now, retrying)


def failed_markets_today(s: Session, now: datetime) -> list[dict]:
    """Needed markets with no picks today that failed, or weren't run and the session is over:
    `[{market, reason, retryable, hint, open, at}]` (`reason` is plain language; `open`: the session is on right now; `at`: the failure's
    time, ISO UTC, or None for a scan that never ran). A market past 10:30 whose session is
    still on and has no failure is only late, not listed. `now` is aware."""
    day = now.astimezone(TORONTO).date()
    markets = needed_markets(s, day)
    if not markets:
        return []
    have = scanned_markets(s, day)
    events = _failed_events(s, day, markets)
    out = []
    for m in markets:
        if m in have:
            continue
        if m in events:
            reason, ts = events[m]
            out.append(_failure(m, reason, open=_session_on(m, day, now),
                                at=ts.replace(tzinfo=UTC).isoformat()))
        elif _not_run(m, day, now):
            out.append({"market": m, "reason": NOT_RUN_REASON, "retryable": True, "hint": None,
                        "open": False, "at": None})
    return out


def _first_scan_day(s: Session) -> date | None:
    first_row = s.scalar(select(DayScan.date).order_by(DayScan.date).limit(1))
    first_event = s.scalar(select(DayEvent.ts).where(DayEvent.kind.in_(("SCAN", "DATA")))
                           .order_by(DayEvent.ts).limit(1))
    days = [first_row] if first_row else []
    if first_event:
        days.append(first_event.replace(tzinfo=UTC).astimezone(TORONTO).date())
    return min(days) if days else None


def scan_history(s: Session, account_id: int, today: date, days: int = HISTORY_DAYS,
                 now: datetime | None = None) -> list[dict]:
    """Up to `days` of the account's market days, newest first, back to the first stored scan
    (or today alone before any). `now` (aware) defaults to the end of `today`."""
    acc = get_account(s, account_id)
    if not acc.scan_on:
        return []
    now = now or datetime.combine(today, time(23, 59), TORONTO)
    first = _first_scan_day(s) or today
    out: list[dict] = []
    d = today
    while len(out) < days and d >= min(first, today):
        if _open_markets(acc, d):
            v = _view(s, acc, d, now)
            if v["state"] in ("IDLE",):
                break
            out.append({"date": v["date"], "state": v["state"], "count": len(v["picks"]),
                        "sources": v["sources"], "buy_signals": v["buy_signals"],
                        "checked": _daily_run_done(s, d), "failed": v["failed"],
                        "groups": v["groups"]})
        d -= timedelta(days=1)
    return out
