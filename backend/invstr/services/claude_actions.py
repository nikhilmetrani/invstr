"""The log of changes Claude applied through the connection (one row per confirmed write)."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from invstr.models import ClaudeAction


def record_action(s: Session, *, tool: str, summary: str, reason: str, now: datetime,
                  account_id: int | None = None, strategy_id: int | None = None,
                  plan_id: int | None = None) -> ClaudeAction:
    """Add a row (flushes; the caller commits). `now` is the app clock's time."""
    stamp = now.astimezone(UTC).replace(tzinfo=None) if now.tzinfo else now
    row = ClaudeAction(created_at=stamp, tool=tool, summary=summary, reason=reason,
                       account_id=account_id, strategy_id=strategy_id, plan_id=plan_id)
    s.add(row)
    s.flush()
    return row


def list_actions(s: Session, *, limit: int = 50, offset: int = 0,
                 account_id: int | None = None) -> dict:
    """Newest first. `created_at` is ISO UTC with a Z. With `account_id`, only the actions on
    that account and those on no account (strategies, watchlists)."""
    limit, offset = max(1, min(limit, 500)), max(0, offset)
    where = () if account_id is None else (or_(ClaudeAction.account_id == account_id,
                                               ClaudeAction.account_id.is_(None)),)
    total = s.scalar(select(func.count()).select_from(ClaudeAction).where(*where))
    rows = s.scalars(select(ClaudeAction).where(*where).order_by(ClaudeAction.id.desc())
                     .limit(limit).offset(offset))
    return {"total": total, "offset": offset, "actions": [
        {"id": a.id, "created_at": a.created_at.isoformat() + "Z", "tool": a.tool,
         "summary": a.summary, "reason": a.reason, "account_id": a.account_id,
         "strategy_id": a.strategy_id, "plan_id": a.plan_id} for a in rows]}
