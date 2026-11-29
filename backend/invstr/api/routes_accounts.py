"""Accounts: list, create, the all-accounts summary and per-account settings."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import select

from invstr.accounts import (
    AccountNameTaken,
    create_account,
    day_settings,
    delete_account,
    get_account,
    set_account_strategies,
    update_account,
    update_day_settings,
)
from invstr.api.deps import AccountDep, SessionDep, now_of, today_of
from invstr.api.routes_import import backfill_or_raise, link, load_symbols, snapshot_into
from invstr.api.schemas import (
    AccountBody,
    AccountSettingsBody,
    DaySettingsBody,
    IbkrImportBody,
    ImportCommitBody,
    ImportPreviewBody,
    WealthsimpleImportBody,
    jsonable,
)
from invstr.data.ibkr import UnknownIbkrAccount
from invstr.data.types import SourceUnavailable
from invstr.day.live import DAY_LOCK
from invstr.engine.daily_run import RUN_LOCK
from invstr.models import Strategy, Symbol
from invstr.paper.cash import deposit
from invstr.paper.imports import (
    ImportRow,
    NoRate,
    parse_template_csv,
    preview,
)
from invstr.paper.wealthsimple import parse_activities, ref_of
from invstr.services.accounts import defaults_view, settings_view, summary_rows
from invstr.services.day import require_day
from invstr.services.overview import account_today_change

router = APIRouter(prefix="/api/accounts")


@router.get("")
def list_accounts(request: Request, s: SessionDep):
    today = today_of(request)
    now = now_of(request)
    rows = summary_rows(s, today)[:-1]  # the last row is the total
    return jsonable([{"id": r["account_id"], "name": r["name"], "platform": r["platform"],
                      "kind": r["kind"],
                      "total_cad": r["total_cad"], "change_pct": r["change_pct"],
                      "today_change_cad": account_today_change(
                          s, r["kind"], r["account_id"], today, r["total_cad"], now)}
                     for r in rows])


@router.post("", status_code=201)
def new_account(body: AccountBody, request: Request, s: SessionDep):
    day = body.kind == "DAY"
    if not day and (body.starting_cash_usd is not None or body.day_settings is not None):
        raise HTTPException(422, "USD cash and day settings are only for day-trading accounts")
    today = today_of(request)
    try:
        acc = create_account(
            s, body.name, body.platform, body.starting_cash_cad, on=today, kind=body.kind,
            day_settings=body.day_settings.model_dump(exclude_unset=True) if body.day_settings
            else None)
        if body.starting_cash_usd is not None:
            deposit(s, body.starting_cash_usd, today, "Starting paper cash",
                    account_id=acc.id, currency="USD")
    except AccountNameTaken as e:
        s.rollback()
        raise HTTPException(409, str(e)) from e
    except ValueError as e:  # a day setting is out of range
        s.rollback()
        raise HTTPException(422, str(e)) from e
    s.commit()
    row = next(r for r in summary_rows(s, today) if r["account_id"] == acc.id)
    return jsonable({"id": acc.id, "name": acc.name, "platform": acc.platform, "kind": acc.kind,
                     "total_cad": row["total_cad"], "change_pct": row["change_pct"]})


@router.delete("/{account_id}", status_code=204)
def remove_account(account_id: AccountDep, s: SessionDep):
    """Delete an account with its cash, holdings, orders, trades and history."""
    day = get_account(s, account_id).kind == "DAY"
    if not RUN_LOCK.acquire():
        raise HTTPException(409, "a daily run is in progress, try again shortly")
    try:
        if day and not DAY_LOCK.acquire():  # the live loop works on DAY accounts
            raise HTTPException(409, "the day-trading loop is processing a minute, "
                                     "try again shortly")
        try:
            delete_account(s, account_id)
            s.commit()
        except ValueError as e:  # the only account
            s.rollback()
            raise HTTPException(409, str(e)) from e
        finally:
            if day:
                DAY_LOCK.release()
    finally:
        RUN_LOCK.release()


@router.get("/summary")
def summary(request: Request, s: SessionDep):
    return jsonable(summary_rows(s, today_of(request)))


@router.get("/defaults")
def read_defaults(s: SessionDep, kind: str):
    """What a new INVESTING or DAY account starts with (the New account page's "Defaults")."""
    if kind not in ("INVESTING", "DAY"):
        raise HTTPException(422, "kind must be INVESTING or DAY")
    return defaults_view(s, kind)


@router.get("/{account_id}/settings")
def read_settings(account_id: AccountDep, s: SessionDep):
    return settings_view(s, account_id)


def _day_settings_view(s, account_id: int) -> dict:
    try:
        require_day(s, account_id)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return jsonable(day_settings(s, account_id))


@router.get("/{account_id}/day-settings")
def read_day_settings(account_id: AccountDep, s: SessionDep):
    return _day_settings_view(s, account_id)


@router.patch("/{account_id}/day-settings")
def write_day_settings(account_id: AccountDep, body: DaySettingsBody, request: Request,
                       s: SessionDep):
    _day_settings_view(s, account_id)  # 422 for an investing account
    try:
        update_day_settings(s, account_id, today=today_of(request),
                            **body.model_dump(exclude_unset=True))
    except ValueError as e:
        s.rollback()
        raise HTTPException(422, str(e)) from e
    s.commit()
    return _day_settings_view(s, account_id)


@router.patch("/{account_id}")
@router.put("/{account_id}/settings")
def write_settings(account_id: AccountDep, body: AccountSettingsBody, s: SessionDep):
    changes = body.model_dump(exclude_none=True)
    if "max_short_pct" in body.model_fields_set:  # an explicit null means no cap
        changes["max_short_pct"] = body.max_short_pct
    strategy_ids = changes.pop("strategy_ids", None)
    try:
        if strategy_ids is not None:
            known = set(s.scalars(select(Strategy.id)))
            if not set(strategy_ids) <= known:
                raise ValueError("unknown strategy id")
        update_account(s, account_id, **changes)
        if strategy_ids is not None:
            set_account_strategies(s, account_id, strategy_ids)
    except ValueError as e:
        s.rollback()
        raise HTTPException(422, str(e)) from e
    s.commit()
    return settings_view(s, account_id)


@router.post("/{account_id}/import/preview")
def import_preview(account_id: AccountDep, body: ImportPreviewBody, s: SessionDep):
    if body.csv is not None:
        try:
            rows = parse_template_csv(body.csv)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
    else:
        rows = []
        for r in body.rows or []:
            if r.symbol_id is None:
                rows.append(ImportRow(r.ticker.upper(), r.exchange, r.currency.upper(),
                                      r.shares, r.avg_cost))
                continue
            sym = s.get(Symbol, r.symbol_id)
            if sym is None:
                raise HTTPException(422, "unknown symbol_id")
            rows.append(ImportRow(sym.ticker, sym.exchange, sym.currency, r.shares,
                                  r.avg_cost, sym.id))
    return jsonable(preview(s, rows))


@router.post("/{account_id}/import/wealthsimple")
def import_wealthsimple(account_id: AccountDep, body: WealthsimpleImportBody, s: SessionDep):
    """Preview one Wealthsimple account from an activities export. With several accounts in the
    file and none chosen, returns the list to choose from and an empty preview."""
    try:
        accts = parse_activities(body.csv)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    listing = [{"key": a.key, "label": a.label} for a in accts]
    chosen = next((a for a in accts if a.key == body.account), None)
    if body.account is not None and chosen is None:
        raise HTTPException(422, f"account {body.account} is not in this file")
    if chosen is None and len(accts) == 1:
        chosen = accts[0]
    if chosen is None:
        return jsonable({"accounts": listing, "account": None, "ref": None, "preview": [],
                         "cash": {"CAD": "0", "USD": "0"}, "notes": []})
    return jsonable({"accounts": listing, "account": chosen.key, "ref": ref_of(chosen.key),
                     "preview": preview(s, chosen.rows), "cash": chosen.cash, "notes": chosen.notes})


@router.post("/{account_id}/import/ibkr")
def import_ibkr(account_id: AccountDep, body: IbkrImportBody, request: Request, s: SessionDep):
    reader = request.app.state.portfolio_reader
    if not request.app.state.ibkr_enabled:
        raise HTTPException(409, "IBKR not enabled")
    try:
        pf = reader(body.account_code)
    except UnknownIbkrAccount as e:
        raise HTTPException(422, str(e)) from e
    except SourceUnavailable as e:
        raise HTTPException(503, "IBKR gateway not connected") from e
    return jsonable({"accounts": pf.accounts, "preview": preview(s, pf.rows), "cash": pf.cash})


@router.post("/{account_id}/import")
def import_holdings(account_id: AccountDep, body: ImportCommitBody, request: Request,
                    s: SessionDep):
    if len({r.symbol_id for r in body.rows}) != len(body.rows):
        raise HTTPException(422, "duplicate symbol in rows")
    symbols = load_symbols(s, body.rows)
    backfill_or_raise(s, request, list(symbols.values()))
    try:
        snapshot_into(s, request, account_id, symbols, body.rows, body.cash, body.replace)
        if body.external_ref is not None:
            link(s, account_id, body.external_ref)
    except NoRate as e:
        s.rollback()
        raise HTTPException(422, str(e)) from e
    except ValueError as e:  # not empty without replace
        s.rollback()
        raise HTTPException(409, str(e)) from e
    s.commit()
    return settings_view(s, account_id)
