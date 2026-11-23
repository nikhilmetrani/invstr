"""Confirmation tokens for write tools: a preview issues one, the confirm call takes it.

A token is random, single use, valid 10 minutes and bound to the tool name and its exact
arguments. Tokens live in memory, so a restart just means previewing again."""

from __future__ import annotations

import json
import secrets
import threading
import time

TTL_SECONDS = 600

_lock = threading.Lock()
_tokens: dict[str, tuple[str, str, str, float]] = {}  # token -> (tool, args, summary, expires)


def _now() -> float:
    return time.monotonic()


def _key(args: dict) -> str:
    return json.dumps(args, sort_keys=True, default=str)


def issue(tool: str, args: dict, summary: str) -> str:
    """A new token for this preview of `tool` with `args`, remembering its summary."""
    token = secrets.token_urlsafe(16)
    now = _now()
    with _lock:
        for t in [t for t, v in _tokens.items() if v[3] <= now]:
            del _tokens[t]
        _tokens[token] = (tool, _key(args), summary, now + TTL_SECONDS)
    return token


def take(token: str, tool: str, args: dict) -> str | None:
    """The preview's summary if `token` is live and was issued for this tool and these
    arguments, else None. Either way the token is used up."""
    with _lock:
        found = _tokens.pop(token, None)
    if found is None:
        return None
    t, key, summary, expires = found
    if expires <= _now() or t != tool or key != _key(args):
        return None
    return summary
