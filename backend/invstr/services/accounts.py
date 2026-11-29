"""Account JSON shared by the HTTP routes and the MCP tools."""

from __future__ import annotations

from sqlalchemy import func, select

from invstr.account_stocks import stock_setting
from invstr.accounts import DaySettings, account_strategy_ids, get_account, new_account_defaults
from invstr.api.schemas import jsonable
from invstr.models import Account, AccountStrategy, DayAccountSettings, Strategy
from invstr.money import cash
from invstr.paper.valuation import all_accounts_summary


def _settings_values(a, strategy_ids) -> dict:
    """An account's (or a new one's) settings, without name and platform."""
    return {
        "risk_pct": a.risk_pct, "concentration_pct": a.concentration_pct,
        "stop_pct": a.stop_pct, "commission_per_trade": a.commission_per_trade,
        "fx_fee_kind": a.fx_fee_kind, "fx_fee_value": a.fx_fee_value,
        "auto_trade": a.auto_trade, "short_enabled": a.short_enabled,
        "short_margin_pct": a.short_margin_pct, "borrow_fee_pct": a.borrow_fee_pct,
        "short_stop_pct": a.short_stop_pct, "max_short_pct": a.max_short_pct,
        "strategy_ids": sorted(strategy_ids), **stock_setting(a),
    }


def settings_view(s, account_id: int) -> dict:
    a = get_account(s, account_id)
    return jsonable({"name": a.name, "platform": a.platform,
                     **_settings_values(a, account_strategy_ids(s, account_id))})


def defaults_view(s, kind: str) -> dict:
    """What a new account of this kind starts with, shaped like the settings views:
    `settings` (no name/platform) and `day_settings` (None for INVESTING)."""
    d = new_account_defaults(s, kind)
    day = d["day_settings"]
    return jsonable({
        "settings": _settings_values(Account(**d["account"]), d["strategy_ids"]),
        "day_settings": None if day is None else DaySettings(**day, sell_at_close_from=None),
    })


def _claude_test(s, account_id: int) -> Strategy | None:
    """The strategy Claude created that a test account (platform "Paper test") runs, if any."""
    acc = s.get(Account, account_id)
    if acc is None or acc.platform != "Paper test":
        return None
    return s.scalar(select(Strategy).join(AccountStrategy, AccountStrategy.strategy_id == Strategy.id)
                    .where(AccountStrategy.account_id == account_id, Strategy.created_by == "claude")
                    .order_by(Strategy.id))


def _setups(s) -> dict[int, dict]:
    """What each account is set to do, by account id (a few grouped queries). Strategies count
    only the active (non-archived) ones, as the account settings picker lists them."""
    counts = dict(s.execute(
        select(AccountStrategy.account_id, func.count())
        .join(Strategy, Strategy.id == AccountStrategy.strategy_id)
        .where(Strategy.archived.is_(False)).group_by(AccountStrategy.account_id)).all())
    day = {d.account_id: d for d in s.scalars(select(DayAccountSettings))}
    out = {}
    for a in s.scalars(select(Account)):
        d = day.get(a.id)
        out[a.id] = {
            "strategy_count": counts.get(a.id, 0), "watchlists_all": a.watchlists_all,
            "watchlist_count": len(a.watchlist_ids), "watchlist_ids": list(a.watchlist_ids), "scan_on": a.scan_on,
            "scan_markets": list(a.scan_markets), "scan_top_n": a.scan_top_n,
            "auto_trade": a.auto_trade,
            "day": None if a.kind != "DAY" else {
                "max_open_positions": d.max_open_positions if d else 5,
                "max_trades_per_day": d.max_trades_per_day if d else 10},
        }
    return out


def summary_rows(s, today) -> list[dict]:
    """all_accounts_summary with change_pct rounded to 2 places. A strategy test account of a
    strategy Claude created carries `created_by` "claude" and that strategy's `reason`."""
    out = []
    setups = _setups(s)
    for r in all_accounts_summary(s, today):
        st = None if r["account_id"] is None else _claude_test(s, r["account_id"])
        out.append({**r, "change_pct": None if r["change_pct"] is None else cash(r["change_pct"]),
                    "setup": None if r["account_id"] is None else setups.get(r["account_id"]),
                    "created_by": None if st is None else "claude",
                    "reason": None if st is None else st.reason})
    return out
