"""What every MCP tool needs: its own DB session, the app's clock and today's date."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy.orm import Session

from invstr.api.deps import today_from_state


def with_session[T](state, fn: Callable[[Session], T]) -> T:
    """Run `fn` in its own session (as a route does): commit on success, roll back on error.

    A LookupError or ValueError (unknown id, invalid input) becomes a ToolError, the only
    kind of error whose message reaches Claude."""
    with state.session_factory() as s:
        try:
            out = fn(s)
            s.commit()
            return out
        except (LookupError, ValueError) as e:
            s.rollback()
            raise ToolError(str(e)) from e
        except Exception:
            s.rollback()
            raise


def today(state) -> date:
    return today_from_state(state)
