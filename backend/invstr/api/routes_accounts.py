"""Accounts: list, create, the all-accounts summary and per-account settings."""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import select

from invstr.accounts import (
    account_strategy_ids,
    create_account,
    get_account,
    set_account_strategies,
    update_account,
)
from invstr.api.deps import AccountDep, SessionDep, now_of, today_of
from invstr.api.schemas import (
    AccountBody,
    AccountSettingsBody,
    IbkrImportBody,
    ImportCommitBody,
    ImportPreviewBody,
    WealthsimpleImportBody,
    jsonable,
)
from invstr.calendar import latest_completed_session
from invstr.data.ibkr import UnknownIbkrAccount
from invstr.data.types import SourceUnavailable
from invstr.engine.daily_run import RUN_LOCK, backfill_bars
from invstr.models import Strategy, Symbol
from invstr.money import cash
from invstr.paper.imports import (
    ImportRow,
    NoRate,
    PreviewRow,
    import_snapshot,
    parse_template_csv,
    preview,
)
from invstr.paper.valuation import all_accounts_summary
from invstr.paper.wealthsimple import parse_activities

router = APIRouter(prefix="/api/accounts")


def summary_rows(s, today) -> list[dict]:
    """all_accounts_summary with change_pct rounded to 2 places."""
    return [{**r, "change_pct": None if r["change_pct"] is None else cash(r["change_pct"])}
            for r in all_accounts_summary(s, today)]


@router.get("")
def list_accounts(request: Request, s: SessionDep):
    rows = summary_rows(s, today_of(request))[:-1]  # the last row is the total
    return jsonable([{"id": r["account_id"], "name": r["name"], "platform": r["platform"],
                      "total_cad": r["total_cad"], "change_pct": r["change_pct"]}
                     for r in rows])


@router.post("", status_code=201)
def new_account(body: AccountBody, request: Request, s: SessionDep):
    try:
        acc = create_account(s, body.name, body.platform, body.starting_cash_cad,
                             on=today_of(request))
    except ValueError as e:  # the name is already taken (blank names fail validation)
        s.rollback()
        raise HTTPException(409, str(e)) from e
    s.commit()
    row = next(r for r in summary_rows(s, today_of(request)) if r["account_id"] == acc.id)
    return jsonable({"id": acc.id, "name": acc.name, "platform": acc.platform,
                     "total_cad": row["total_cad"], "change_pct": row["change_pct"]})


@router.get("/summary")
def summary(request: Request, s: SessionDep):
    return jsonable(summary_rows(s, today_of(request)))


def _settings_view(s, account_id: int) -> dict:
    a = get_account(s, account_id)
    return jsonable({
        "name": a.name, "platform": a.platform, "risk_pct": a.risk_pct,
        "concentration_pct": a.concentration_pct, "stop_pct": a.stop_pct,
        "commission_per_trade": a.commission_per_trade, "fx_fee_kind": a.fx_fee_kind,
        "fx_fee_value": a.fx_fee_value,
        "strategy_ids": sorted(account_strategy_ids(s, account_id)),
    })


@router.get("/{account_id}/settings")
def read_settings(account_id: AccountDep, s: SessionDep):
    return _settings_view(s, account_id)


@router.put("/{account_id}/settings")
def write_settings(account_id: AccountDep, body: AccountSettingsBody, s: SessionDep):
    changes = body.model_dump(exclude_none=True)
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
    return _settings_view(s, account_id)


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
        return jsonable({"accounts": listing, "account": None, "preview": [],
                         "cash": {"CAD": "0", "USD": "0"}, "notes": []})
    return jsonable({"accounts": listing, "account": chosen.key, "preview": preview(s, chosen.rows),
                     "cash": chosen.cash, "notes": chosen.notes})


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
    symbols = {sym.id: sym for sym in s.scalars(
        select(Symbol).where(Symbol.id.in_({r.symbol_id for r in body.rows})))}
    if len(symbols) != len({r.symbol_id for r in body.rows}):
        raise HTTPException(422, "unknown symbol_id")
    if len({r.symbol_id for r in body.rows}) != len(body.rows):
        raise HTTPException(422, "duplicate symbol in rows")
    # Value the holdings at market, not avg_cost: fetch history for symbols without any
    # bar first (under RUN_LOCK, as it uses the runs' data sources and client id).
    if not RUN_LOCK.acquire():
        raise HTTPException(409, "a daily run is in progress, try again shortly")
    try:
        through = latest_completed_session(now_of(request)) or today_of(request)
        missing = backfill_bars(s, [symbols[r.symbol_id] for r in body.rows], through,
                                request.app.state.sources)
        s.commit()  # keep fetched bars even if the import itself is refused
    finally:
        RUN_LOCK.release()
    if missing:
        raise HTTPException(422, f"no price data for: {', '.join(missing)}")
    rows = [PreviewRow(ImportRow(symbols[r.symbol_id].ticker, symbols[r.symbol_id].exchange,
                                 symbols[r.symbol_id].currency, Decimal(r.shares), r.avg_cost),
                       r.symbol_id, r.shares, "OK") for r in body.rows]
    try:
        import_snapshot(s, account_id=account_id, rows=rows,
                        cash={"CAD": body.cash.CAD, "USD": body.cash.USD},
                        on=today_of(request), replace=body.replace)
    except NoRate as e:
        s.rollback()
        raise HTTPException(422, str(e)) from e
    except ValueError as e:  # not empty without replace
        s.rollback()
        raise HTTPException(409, str(e)) from e
    s.commit()
    return _settings_view(s, account_id)
