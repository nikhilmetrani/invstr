"""The stocks an account's strategies may buy on a day: its watchlists plus, when its morning
scan is on, that day's stored top picks per market."""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.models import Account, DayScan, Watchlist, WatchlistItem

MARKETS = ("US", "CA")
MAX_TOP_N = 50


def watchlist_symbols(s: Session, acc: Account) -> set[int]:
    """Symbols on the account's watchlists: every watchlist when `watchlists_all`."""
    q = select(WatchlistItem.symbol_id)
    if not acc.watchlists_all:
        if not acc.watchlist_ids:
            return set()
        q = q.where(WatchlistItem.watchlist_id.in_(acc.watchlist_ids))
    return set(s.scalars(q))


def scan_symbols(s: Session, acc: Account, day: date, side: str = "UP") -> set[int]:
    """With the scan on, the top `scan_top_n` picks by rank per market in `scan_markets` from
    the morning scan stored for `day` on `side` (UP gainers, DOWN losers); otherwise none."""
    if not acc.scan_on:
        return set()
    out: set[int] = set()
    for market in acc.scan_markets:
        out |= set(s.scalars(select(DayScan.symbol_id).where(
            DayScan.date == day, DayScan.market == market, DayScan.side == side)
            .order_by(DayScan.rank, DayScan.id).limit(acc.scan_top_n)))
    return out


def stocks_for(s: Session, acc: Account, day: date, direction: str = "LONG") -> set[int]:
    """Every stock the account's strategies may buy (LONG) or short (SHORT) on `day`: the
    watchlists plus the scan's gainers for longs, its losers for shorts."""
    return watchlist_symbols(s, acc) | scan_symbols(
        s, acc, day, side="UP" if direction == "LONG" else "DOWN")


def scanned_markets(s: Session, day: date) -> set[str]:
    """The markets with a morning scan stored for `day`: their gainers (UP) rows. Losers alone
    don't count, so a failed gainers scan is never masked by a losers scan that worked."""
    return set(s.scalars(select(DayScan.market).where(
        DayScan.date == day, DayScan.side == "UP").distinct()))


def scan_stored(s: Session, day: date, markets) -> bool:
    """Whether a morning scan of `day` is stored for any of `markets`."""
    return bool(scanned_markets(s, day) & set(markets))


def stock_setting(acc: Account) -> dict:
    """The account's stock choice as JSON-ready values."""
    return {"watchlists_all": acc.watchlists_all, "watchlist_ids": list(acc.watchlist_ids),
            "scan_on": acc.scan_on, "scan_markets": list(acc.scan_markets),
            "scan_top_n": acc.scan_top_n}


def clean_stock_setting(s: Session, acc: Account, changes: dict) -> dict:
    """Validate a partial change of the stock choice against the account's current values;
    returns the cleaned values (ValueError when one is invalid)."""
    out = {}
    for k in ("watchlists_all", "scan_on"):
        if k in changes:
            if not isinstance(changes[k], bool):
                raise ValueError(f"{k} must be true or false")
            out[k] = changes[k]
    if "watchlist_ids" in changes:
        ids = changes["watchlist_ids"]
        if not isinstance(ids, list) or any(isinstance(i, bool) or not isinstance(i, int)
                                            for i in ids):
            raise ValueError("watchlist_ids must be a list of watchlist ids")
        ids = list(dict.fromkeys(ids))
        known = set(s.scalars(select(Watchlist.id).where(Watchlist.id.in_(ids))))
        missing = [i for i in ids if i not in known]
        if missing:
            raise ValueError(f"unknown watchlist ids: {missing}")
        out["watchlist_ids"] = ids
    if "scan_markets" in changes:
        markets = changes["scan_markets"]
        if not isinstance(markets, list) or not set(markets) <= set(MARKETS):
            raise ValueError("scan_markets must be a list of US and/or CA")
        out["scan_markets"] = [m for m in MARKETS if m in markets]
    if "scan_top_n" in changes:
        n = changes["scan_top_n"]
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= MAX_TOP_N:
            raise ValueError(f"scan_top_n must be a whole number from 1 to {MAX_TOP_N}")
        out["scan_top_n"] = n
    if out.get("scan_on", acc.scan_on) and not out.get("scan_markets", acc.scan_markets):
        raise ValueError("pick at least one market for the morning scan")
    return out
