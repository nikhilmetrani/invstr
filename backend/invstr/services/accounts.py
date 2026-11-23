"""Account JSON shared by the HTTP routes and the MCP tools."""

from __future__ import annotations

from invstr.accounts import account_strategy_ids, get_account
from invstr.api.schemas import jsonable
from invstr.money import cash
from invstr.paper.valuation import all_accounts_summary


def settings_view(s, account_id: int) -> dict:
    a = get_account(s, account_id)
    return jsonable({
        "name": a.name, "platform": a.platform, "risk_pct": a.risk_pct,
        "concentration_pct": a.concentration_pct, "stop_pct": a.stop_pct,
        "commission_per_trade": a.commission_per_trade, "fx_fee_kind": a.fx_fee_kind,
        "fx_fee_value": a.fx_fee_value, "auto_trade": a.auto_trade,
        "strategy_ids": sorted(account_strategy_ids(s, account_id)),
    })


def summary_rows(s, today) -> list[dict]:
    """all_accounts_summary with change_pct rounded to 2 places."""
    return [{**r, "change_pct": None if r["change_pct"] is None else cash(r["change_pct"])}
            for r in all_accounts_summary(s, today)]
