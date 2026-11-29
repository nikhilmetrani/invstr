"""Research notes (saved by Claude over MCP) and the request texts that ask for them.

Shared by the HTTP routes and the MCP tools: functions raise LookupError / ValueError."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.accounts import list_accounts, require_investing
from invstr.calendar import TORONTO
from invstr.direction import SHORT
from invstr.engine.signals import visible_signals
from invstr.models import HoldingPlan, PlanStep, Position, ResearchNote, Symbol
from invstr.money import qty_str
from invstr.services.scan_view import account_scan

STANCES = ("BULLISH", "NEUTRAL", "BEARISH")
MAX_NOTES = 20
MAX_SUMMARY = 1200
MAX_LIST = 10
MAX_CONTEXT = 80

_SUFFIXES = (".TO", "-T", ".V")
_SAVE_FALLBACK = " If the save_research tool isn't available, give me the notes here instead."

_ASK = ("For each stock find recent news, upcoming dates (earnings, dividends, events), the main "
        "risks, and give a bullish, neutral or bearish read. Then save the results with the "
        "`save_research` tool: one note per stock, with sources (title and link)."
        + _SAVE_FALLBACK)


# ---- validation and storage -------------------------------------------------------------

def _text(v, what: str, limit: int, *, required: bool = True) -> str:
    if not isinstance(v, str):
        raise ValueError(f"{what} must be text")  # noqa: TRY004
    v = v.strip()
    if required and not v:
        raise ValueError(f"{what} is empty")
    if len(v) > limit:
        raise ValueError(f"{what} is {len(v)} characters; the limit is {limit}")
    return v


def _list(v, what: str) -> list:
    if v is None:
        return []
    if not isinstance(v, list):
        raise ValueError(f"{what} must be a list")  # noqa: TRY004
    if len(v) > MAX_LIST:
        raise ValueError(f"{what} has {len(v)} items; the limit is {MAX_LIST}")
    return v


def _clean(note: dict, who: str) -> dict:
    stance = note.get("stance")
    if isinstance(stance, str):
        stance = stance.strip().upper()
    if stance not in STANCES:
        raise ValueError(f"{who}: stance must be BULLISH, NEUTRAL or BEARISH")
    try:
        summary = _text(note.get("summary"), "summary", MAX_SUMMARY)
        context = _text(note.get("context") or "", "context", MAX_CONTEXT, required=False)
        dates = []
        for d in _list(note.get("key_dates"), "key_dates"):
            if not isinstance(d, dict):
                raise ValueError("each key date needs a date and a text")  # noqa: TRY004
            try:
                when = date.fromisoformat(str(d.get("date")))
            except ValueError:
                raise ValueError(f"key date {d.get('date')!r} is not YYYY-MM-DD") from None
            dates.append({"date": when.isoformat(), "text": _text(d.get("text"), "key date text", 300)})
        risks = [_text(r, "risk", 300) for r in _list(note.get("risks"), "risks")]
        sources = []
        for src in _list(note.get("sources"), "sources"):
            if not isinstance(src, dict):
                raise ValueError("each source needs a title and a url")  # noqa: TRY004
            url = _text(src.get("url"), "source url", 2000)
            parsed = urlparse(url)
            if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url):
                raise ValueError(f"source url {url!r} must not contain spaces or control characters")
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ValueError(f"source url {url!r} must start with http:// or https://")
            sources.append({"title": _text(src.get("title") or url, "source title", 300), "url": url})
    except ValueError as e:
        raise ValueError(f"{who}: {e}") from None
    return {"stance": stance, "summary": summary, "key_dates": dates, "risks": risks,
            "sources": sources, "context": context}


def _label(sym: Symbol) -> str:
    return f"{sym.ticker} ({sym.exchange or '-'}, {sym.currency})"


def _lookup(s: Session, ticker: str) -> tuple[str, list[Symbol], str | None]:
    """(ticker as looked up, its listings, the stripped suffix if one was removed).

    Tickers are stored without an exchange suffix (TSX stocks are "SHOP" on TSE in CAD), so
    "SHOP.TO" is tried as "SHOP" when the full text is unknown."""
    t = (ticker or "").strip().upper()
    if not t:
        raise ValueError("a ticker is needed")
    found = list(s.scalars(select(Symbol).where(Symbol.ticker == t).order_by(Symbol.id)))
    if found:
        return t, found, None
    for suf in _SUFFIXES:
        if t.endswith(suf) and len(t) > len(suf):
            base = t[: -len(suf)]
            found = list(s.scalars(select(Symbol).where(Symbol.ticker == base).order_by(Symbol.id)))
            return (base if found else t), found, suf
    return t, [], None


def _unknown(t: str, suffix: str | None) -> ValueError:
    msg = (f"unknown ticker {t}; invstr only researches stocks it tracks. Add it first (search "
           "for it in invstr, or add it to a watchlist); with write access Claude can add it "
           "with add_to_watchlist.")
    if suffix:
        msg += (f" invstr stores tickers without an exchange suffix, so {suffix} was dropped "
                "before looking it up.")
    return ValueError(msg)


def find_symbol(s: Session, ticker: str, currency: str | None = None,
                exchange: str | None = None) -> Symbol:
    """The one listing of `ticker` (narrowed by currency/exchange); ValueError when the ticker is unknown, has no such listing, or still matches several."""
    t, found, suffix = _lookup(s, ticker)
    if not found:
        raise _unknown(t, suffix)
    if currency:
        found = [x for x in found if x.currency.upper() == currency.strip().upper()]
    if exchange:
        found = [x for x in found if x.exchange.upper() == exchange.strip().upper()]
    if not found:
        raise ValueError(f"{t} has no listing with that exchange or currency")
    if len(found) > 1:
        names = " and ".join(_label(x) for x in found)
        raise ValueError(f"{t} matches {names}; give the exchange or currency")
    return found[0]


def add_notes(s: Session, notes: list[dict], *, reason: str,
              created_by: str = "claude") -> list[ResearchNote]:
    """Validate every note first (nothing is stored when one fails), then add and flush."""
    if not isinstance(notes, list) or not 1 <= len(notes) <= MAX_NOTES:
        raise ValueError(f"send 1 to {MAX_NOTES} notes per call")
    prepared = []
    for n in notes:
        if not isinstance(n, dict):
            raise ValueError("each note must be an object")  # noqa: TRY004
        sym = find_symbol(s, n.get("ticker"), n.get("currency"), n.get("exchange"))
        prepared.append((sym, _clean(n, sym.ticker)))
    now = datetime.now(UTC).replace(tzinfo=None)
    rows = [ResearchNote(symbol_id=sym.id, created_at=now, created_by=created_by,
                         reason=reason or "", **fields) for sym, fields in prepared]
    s.add_all(rows)
    s.flush()
    return rows


def note_json(n: ResearchNote, ticker: str) -> dict:
    return {"id": n.id, "symbol_id": n.symbol_id, "ticker": ticker,
            "created_at": n.created_at.replace(tzinfo=UTC).isoformat(), "stance": n.stance,
            "summary": n.summary, "key_dates": n.key_dates, "risks": n.risks,
            "sources": n.sources, "context": n.context, "created_by": n.created_by,
            "reason": n.reason}


def latest_for(s: Session, symbol_ids: list[int]) -> dict[int, dict]:
    """The newest note of each stock that has one."""
    out: dict[int, dict] = {}
    if not symbol_ids:
        return out
    rows = s.execute(
        select(ResearchNote, Symbol.ticker).join(Symbol, Symbol.id == ResearchNote.symbol_id)
        .where(ResearchNote.symbol_id.in_(symbol_ids))
        .order_by(ResearchNote.created_at.desc(), ResearchNote.id.desc()))
    for n, ticker in rows:
        out.setdefault(n.symbol_id, note_json(n, ticker))
    return out


def notes_for(s: Session, symbol_id: int, limit: int | None = None) -> list[dict]:
    """A stock's notes, newest first."""
    sym = s.get(Symbol, symbol_id)
    if sym is None:
        raise LookupError(f"stock {symbol_id} not found")
    q = (select(ResearchNote).where(ResearchNote.symbol_id == symbol_id)
         .order_by(ResearchNote.created_at.desc(), ResearchNote.id.desc()))
    if limit:
        q = q.limit(limit)
    return [note_json(n, sym.ticker) for n in s.scalars(q)]


def delete_note(s: Session, note_id: int) -> None:
    n = s.get(ResearchNote, note_id)
    if n is None:
        raise LookupError(f"research note {note_id} not found")
    s.delete(n)
    s.flush()


# ---- request texts ----------------------------------------------------------------------

def resolve_account(s: Session, text: str | None) -> int | None:
    """An INVESTING account id from what the user typed in the prompt dialog: blank is None
    (the first investing account), digits an account id, else an exact then a unique partial
    name match (ignoring case). ValueError lists the investing accounts when nothing fits."""
    q = (text or "").strip()
    if not q:
        return None
    if q.isdigit():
        return int(q)
    inv = [a for a in list_accounts(s) if a.kind == "INVESTING"]
    low = q.lower()
    hits = [a for a in inv if a.name.lower() == low] or [a for a in inv if low in a.name.lower()]
    if len(hits) == 1:
        return hits[0].id
    names = ", ".join(f'"{a.name}"' for a in inv) or "none"
    why = "matches several accounts" if hits else "matches no investing account"
    raise ValueError(f'"{q}" {why}; your investing accounts are: {names}')


def _account(s: Session, account_id: int | None):
    """The account, or the first INVESTING one; None when there is none."""
    if account_id is not None:
        return require_investing(s, account_id, "research")
    return next((a for a in list_accounts(s) if a.kind == "INVESTING"), None)


def _holding(s: Session, account_id: int, symbol_id: int) -> str | None:
    pos = list(s.scalars(select(Position).where(
        Position.account_id == account_id, Position.symbol_id == symbol_id,
        Position.status == "OPEN")))
    if not pos:
        return None
    shares = sum((p.shares for p in pos), Decimal(0))
    cost = sum((p.shares * p.avg_cost for p in pos), Decimal(0)) / shares if shares else Decimal(0)
    if pos[0].direction == SHORT:  # one direction per stock per account
        return (f"short: {qty_str(shares)} shares at an average price of "
                f"{cost.quantize(Decimal('0.01'))}")
    return f"held: {qty_str(shares)} shares at an average cost of {cost.quantize(Decimal('0.01'))}"


def _plan(s: Session, account_id: int, symbol_id: int) -> str | None:
    plan = s.scalar(select(HoldingPlan).where(
        HoldingPlan.account_id == account_id, HoldingPlan.symbol_id == symbol_id))
    if plan is None:
        return None
    bits = []
    if plan.max_value_cad is not None:
        bits.append(f"cap C${plan.max_value_cad}")
    if plan.exit_price is not None:
        bits.append(f"exit price {plan.exit_price}")
    steps = len(list(s.scalars(select(PlanStep.id).where(PlanStep.plan_id == plan.id))))
    if steps:
        bits.append(f"{steps} planned add step{'s' if steps != 1 else ''}")
    return "plan: " + (", ".join(bits) if bits else "no cap, exit price or steps yet")


def _facts(s: Session, account_id: int | None, sym: Symbol) -> str:
    parts = [f"{sym.ticker} ({sym.name or sym.ticker}, {sym.exchange or 'no exchange'}, {sym.currency})"]
    if account_id is not None:
        for f in (_holding(s, account_id, sym.id), _plan(s, account_id, sym.id)):
            if f:
                parts.append(f)
    return "; ".join(parts)


def request_text(s: Session, symbol_id: int, account_id: int | None = None) -> str:
    """Research request for one stock (the "Research a stock" text and the copy button)."""
    sym = s.get(Symbol, symbol_id)
    if sym is None:
        raise LookupError(f"stock {symbol_id} not found")
    acc = _account(s, account_id)
    head = f"Please research {sym.ticker} for my invstr account"
    head += f" \"{acc.name}\"." if acc else "."
    lines = [head, _facts(s, acc.id if acc else None, sym), _ASK,
             f"Use ticker {sym.ticker} and currency {sym.currency} in the note."]
    return "\n".join(lines)


def stock_prompt(s: Session, ticker: str, account_id: int | None = None) -> str:
    """The "Research a stock" prompt for a ticker; names every listing when it is ambiguous."""
    t, syms, suffix = _lookup(s, ticker)
    if not syms:
        raise _unknown(t, suffix)
    if len(syms) == 1:
        return request_text(s, syms[0].id, account_id)
    acc = _account(s, account_id)
    names = " and ".join(_label(x) for x in syms)
    lines = [f"Please research {t} for my invstr account" + (f" \"{acc.name}\"." if acc else "."),
             f"{t} matches {names}. If it is not clear which one I mean, ask me.",
             *(_facts(s, acc.id if acc else None, x) for x in syms), _ASK,
             "Say which listing a note is for (exchange or currency) when saving it."]
    return "\n".join(lines)


def prompt_morning(s: Session, account_id: int | None, today: date,
                   now: datetime | None = None) -> str:
    """Morning research: today's scan picks, buy signals and holdings of the account."""
    acc = _account(s, account_id)
    if acc is None:
        raise LookupError("no investing account")
    now = now or datetime.now(TORONTO)
    picks = account_scan(s, acc.id, today, now)["picks"]
    sigs = [x for x in visible_signals(s, account_id=acc.id, today=today) if x.side == "BUY"]
    held = list(s.scalars(select(Position.symbol_id).where(
        Position.account_id == acc.id, Position.status == "OPEN").distinct()))
    lines = [f"Morning research for my invstr account \"{acc.name}\", {today.isoformat()}."]
    seen: set[int] = set()

    def add(title: str, ids: list[int], extra: dict[int, str]) -> None:
        ids = [i for i in dict.fromkeys(ids) if i not in seen]
        if not ids:
            return
        seen.update(ids)
        lines.append(f"\n{title}")
        for i in ids:
            sym = s.get(Symbol, i)
            more = "; ".join(x for x in (extra.get(i), _holding(s, acc.id, i),
                                         _plan(s, acc.id, i)) if x)
            lines.append(f"- {sym.ticker} ({sym.name or sym.ticker}, {sym.currency})"
                         + (f": {more}" if more else ""))

    add("Today's buy signals:", [x.symbol_id for x in sigs], {})
    add("Today's scan picks:", [p["symbol_id"] for p in picks],
        {p["symbol_id"]: f"{p['market']} #{p['rank']}, {p['today'].lower()}" for p in picks})
    add("Holdings:", held, {})
    if not seen:
        lines.append("\nThere are no signals, scan picks or holdings today; tell me so.")
    lines += ["", _ASK, 'Use "morning research" as the note context.']
    return "\n".join(lines)


def prompt_review(s: Session, account_id: int | None) -> str:
    """Review of the account's holdings: does each case still hold, what could go wrong."""
    acc = _account(s, account_id)
    if acc is None:
        raise LookupError("no investing account")
    ids = list(s.scalars(select(Position.symbol_id).where(
        Position.account_id == acc.id, Position.status == "OPEN").distinct()))
    lines = [f"Please review the holdings of my invstr account \"{acc.name}\"."]
    if not ids:
        lines.append("It holds nothing right now; tell me so.")
        return "\n".join(lines)
    for i in ids:
        lines.append("- " + _facts(s, acc.id, s.get(Symbol, i)))
    lines += [("For each holding say whether the case for owning it still holds, what changed "
               "recently, what could go wrong, upcoming dates (earnings and the like) and a "
               "bullish, neutral or bearish read. Then save the results with the `save_research` "
               "tool: one note per stock, with sources (title and link)." + _SAVE_FALLBACK),
              'Use "holdings review" as the note context.']
    return "\n".join(lines)
