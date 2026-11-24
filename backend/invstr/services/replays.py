"""Replay views and the start dispatch, shared by the HTTP routes and the MCP tools."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.day.replay import DEFAULT_DAYS, replay_day, replay_result, start_replay
from invstr.models import DayReplay
from invstr.paper.replay import DEFAULT_MONTHS, replay_month, start_invest_replay
from invstr.replays.common import get_replay, replay_positions
from invstr.strategies import get_strategy

__all__ = ["replay_day", "replay_detail", "replay_month", "replay_positions_view", "replay_rows", "start_any_replay"]


def replay_rows(s: Session, kind: str | None = None) -> list[dict]:
    """Every replay (of `kind`, when given), newest first, with its results, without the
    lines (`series`, buy-and-hold's) that GET /api/replays/{id} gives."""
    q = select(DayReplay.id).order_by(DayReplay.id.desc())
    if kind is not None:
        q = q.where(DayReplay.kind == kind)
    return [replay_result(s, i, full=False) for i in list(s.scalars(q))]


def replay_positions_view(s: Session, replay_id: int) -> list[dict]:
    """The replay's positions, each buy paired with its sells (LookupError if unknown)."""
    return replay_positions(s, get_replay(s, replay_id))


def replay_detail(s: Session, replay_id: int) -> dict:
    return replay_result(s, replay_id)


CHOICE_ARGS = ("watchlists_all", "watchlist_ids", "scan_on", "scan_markets", "scan_top_n",
               "broader")


def start_any_replay(s: Session, strategy_id: int, *, today: date, sources: list,
                     days: int | None = None, months: int | None = None,
                     stocks: str | None = None, cash_cad: Decimal | None = None,
                     cash_usd: Decimal | None = None, account_id: int | None = None,
                     created_by: str | None = None, reason: str | None = None,
                     watchlists_all: bool | None = None, watchlist_ids: list[int] | None = None,
                     scan_on: bool | None = None, scan_markets: list[str] | None = None,
                     scan_top_n: int | None = None, broader: bool | None = None) -> DayReplay:
    """Queue a replay; the strategy's kind picks the day replay (`days`) or the investment
    replay (`months`, starting cash). Its stocks: the given watchlists_all, watchlist_ids,
    scan_on, scan_markets, scan_top_n and broader over the prefill (the settings account's
    choice, else the kind's defaults); the old `stocks` (STRATEGY|BROADER) is mapped.
    LookupError for an unknown strategy, ValueError for anything invalid or when a replay is
    already running. Flushes."""
    choice = {"watchlists_all": watchlists_all, "watchlist_ids": watchlist_ids,
              "scan_on": scan_on, "scan_markets": scan_markets, "scan_top_n": scan_top_n,
              "broader": broader}
    if get_strategy(s, strategy_id).kind == "DAY":
        return start_replay(s, strategy_id, days=DEFAULT_DAYS if days is None else days,
                            account_id=account_id, created_by=created_by, reason=reason,
                            today=today, sources=sources, stocks=stocks, **choice)
    extra = {k: v for k, v in (("cash_cad", cash_cad), ("cash_usd", cash_usd)) if v is not None}
    return start_invest_replay(s, strategy_id, months=DEFAULT_MONTHS if months is None else months,
                               stocks=stocks, account_id=account_id, created_by=created_by,
                               reason=reason, today=today, **choice, **extra)
