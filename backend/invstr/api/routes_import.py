"""Holdings import shared by the per-account endpoints, plus whole-file Wealthsimple import.

A Wealthsimple activities export can hold several accounts. Each is imported into the paper
account linked to it (`Account.external_ref`), or into a new one; all in one transaction.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from invstr.accounts import create_account, get_account
from invstr.api.deps import SessionDep, now_of, today_of
from invstr.api.schemas import ImportCash, ImportCommitRow, WsBulkBody, WsFileBody, jsonable
from invstr.calendar import latest_completed_session
from invstr.engine.daily_run import RUN_LOCK, backfill_bars
from invstr.models import Account, Symbol
from invstr.paper.imports import (
    ImportRow,
    NoRate,
    PreviewRow,
    ShortsOpen,
    has_shorts,
    import_snapshot,
    is_empty,
    preview,
)
from invstr.paper.wealthsimple import parse_activities, ref_of

router = APIRouter(prefix="/api/import")

PLATFORM = "Wealthsimple"


def load_symbols(s: Session, rows: list[ImportCommitRow]) -> dict[int, Symbol]:
    ids = {r.symbol_id for r in rows}
    symbols = {sym.id: sym for sym in s.scalars(select(Symbol).where(Symbol.id.in_(ids)))}
    if len(symbols) != len(ids):
        raise HTTPException(422, "unknown symbol_id")
    return symbols


def backfill_or_raise(s: Session, request: Request, symbols: list[Symbol]) -> None:
    """Fetch history for symbols without any bar, so holdings are valued at market.

    Runs under RUN_LOCK (it uses the runs' data sources and client id). Fetched bars are kept
    even if the import is then refused."""
    if not RUN_LOCK.acquire():
        raise HTTPException(409, "a daily run is in progress, try again shortly")
    try:
        through = latest_completed_session(now_of(request)) or today_of(request)
        missing = backfill_bars(s, symbols, through, request.app.state.sources)
        s.commit()
    finally:
        RUN_LOCK.release()
    if missing:
        raise HTTPException(422, f"no price data for: {', '.join(missing)}")


def preview_rows(symbols: dict[int, Symbol], rows: list[ImportCommitRow]) -> list[PreviewRow]:
    return [PreviewRow(ImportRow(symbols[r.symbol_id].ticker, symbols[r.symbol_id].exchange,
                                 symbols[r.symbol_id].currency, r.shares, r.avg_cost),
                       r.symbol_id, r.shares, "OK") for r in rows]


def link(s: Session, account_id: int, ref: str) -> None:
    """Point `ref` at this account only (an earlier link elsewhere moves here)."""
    for other in s.scalars(select(Account).where(Account.external_ref == ref,
                                                 Account.id != account_id)):
        other.external_ref = None
    s.flush()
    get_account(s, account_id).external_ref = ref


def snapshot_into(s: Session, request: Request, account_id: int, symbols: dict[int, Symbol],
                  rows: list[ImportCommitRow], cash: ImportCash, replace: bool) -> None:
    import_snapshot(s, account_id=account_id, rows=preview_rows(symbols, rows),
                    cash={"CAD": cash.CAD, "USD": cash.USD}, on=today_of(request), replace=replace)


def _default_name(s: Session, name: str, key: str, taken: set[str]) -> str:
    base = f"{PLATFORM} {name}".strip()
    if base not in taken and s.scalar(select(Account.id).where(Account.name == base)) is None:
        return base
    return f"{base} (…{key[-4:]})"


@router.post("/wealthsimple/preview")
def wealthsimple_preview(body: WsFileBody, s: SessionDep):
    """Every Wealthsimple account in the file, with the paper account it is linked to."""
    try:
        accts = parse_activities(body.csv)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    out, taken = [], set()
    for a in accts:
        ref = ref_of(a.key)
        linked = s.scalar(select(Account).where(Account.external_ref == ref))
        name = linked.name if linked else _default_name(s, a.name, a.key, taken)
        taken.add(name)
        out.append({
            "key": a.key, "ref": ref, "label": a.label, "default_name": name,
            "linked": None if linked is None else {
                "id": linked.id, "name": linked.name, "empty": is_empty(s, linked.id)},
            "preview": preview(s, a.rows), "cash": a.cash, "notes": a.notes,
        })
    return jsonable({"accounts": out})


@router.post("/wealthsimple")
def wealthsimple_import(body: WsBulkBody, request: Request, s: SessionDep):
    """Import several Wealthsimple accounts at once; nothing is imported if any one fails."""
    all_rows = [r for item in body.items for r in item.rows]
    symbols = load_symbols(s, all_rows)
    for item in body.items:
        owner = s.scalar(select(Account).where(Account.external_ref == item.ref))
        if item.account_id is None and owner is not None:
            raise HTTPException(409, f"{item.ref} was already imported into {owner.name}")
        target = None if item.account_id is None else s.get(Account, item.account_id)
        if item.account_id is not None and target is None:
            raise HTTPException(422, f"account {item.account_id} not found")
        if target is not None and target.kind != "INVESTING":
            raise HTTPException(422, "importing holdings is not available for a "
                                     "day-trading account")
        if target is not None and has_shorts(s, target.id):
            raise HTTPException(409, f"{target.name}: Cover your shorts first")
    needs_ok = [s.get(Account, i.account_id).name for i in body.items
                if i.account_id is not None and not i.replace and not is_empty(s, i.account_id)]
    if needs_ok:
        raise HTTPException(409, f"confirm replacing: {', '.join(needs_ok)}")
    backfill_or_raise(s, request, list(symbols.values()))

    done = []
    try:
        for item in body.items:
            if item.account_id is None:
                acc = create_account(s, item.name, platform=PLATFORM)
            else:
                acc = get_account(s, item.account_id)
            snapshot_into(s, request, acc.id, symbols, item.rows, item.cash, item.replace)
            link(s, acc.id, item.ref)
            done.append({"ref": item.ref, "account_id": acc.id, "name": acc.name})
    except NoRate as e:
        s.rollback()
        raise HTTPException(422, str(e)) from e
    except ShortsOpen as e:
        s.rollback()
        raise HTTPException(409, str(e)) from e
    except ValueError as e:  # a name already in use
        s.rollback()
        raise HTTPException(422, str(e)) from e
    s.commit()
    return jsonable({"imported": done})
