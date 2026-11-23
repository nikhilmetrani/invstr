"""What every MCP tool needs: its own DB session, the app's clock and today's date."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from invstr.accounts import get_account
from invstr.api.deps import today_from_state
from invstr.models import Symbol
from invstr.paper.orders import DuplicateOrder


def with_session[T](state, fn: Callable[[Session], T], *,
                    commit: Callable[[T], bool] | bool = True) -> T:
    """Run `fn` in its own session (as a route does): commit on success, roll back on error.
    `commit` can say otherwise: false (or a function of the result returning false) rolls
    back a successful run too, for a dry run.

    A LookupError or ValueError (unknown id, invalid input) or a DuplicateOrder becomes a
    ToolError, the only kind of error whose message reaches Claude."""
    with state.session_factory() as s:
        try:
            out = fn(s)
            if commit(out) if callable(commit) else commit:
                s.commit()
            else:
                s.rollback()
            return out
        except (LookupError, ValueError, DuplicateOrder) as e:
            s.rollback()
            raise ToolError(str(e)) from e
        except Exception:
            s.rollback()
            raise


def today(state) -> date:
    return today_from_state(state)


def get_account_row(s, account_id: int) -> None:
    """Raise LookupError("account N not found") for an unknown account; replay accounts are
    hidden (list_replays / get_replay are the way to see them)."""
    if get_account(s, account_id).kind == "REPLAY":
        raise LookupError(f"account {account_id} not found")


def find_symbol(s, ref: int | str) -> Symbol:
    """A stored stock by ticker (case-insensitive) or symbol id; ValueError if none or several."""
    if isinstance(ref, str):
        found = list(s.scalars(select(Symbol).where(
            func.upper(Symbol.ticker) == ref.strip().upper()).order_by(Symbol.id)))
        if len(found) > 1:
            options = ", ".join(f"{x.id}: {x.ticker} {x.exchange} {x.currency}" for x in found)
            raise ValueError(f"several stocks match {ref!r}; pass the symbol id ({options})")
        if found:
            return found[0]
        if not ref.strip().isdigit():
            raise ValueError(f"no stock {ref!r} is stored")
        ref = int(ref)
    sym = s.get(Symbol, ref)
    if sym is None:
        raise ValueError(f"no stock {ref!r} is stored")
    return sym
