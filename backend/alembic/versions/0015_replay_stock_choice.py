"""Replays choose their stocks like accounts: watchlists, morning scan, broader list

Revision ID: 0015
Revises: 0014
"""
import json

import sqlalchemy as sa

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

_MARKETS = ["US", "CA"]
_DAY_TOP_N = 20  # what a day replay scanned without a top N


def _day_choice(stocks: str, acc: tuple, defn: dict) -> dict:
    """An old day replay's choice. A replay started since 0014 copied its choice onto its
    REPLAY account (every watchlist or some, and the scan); an older one left the account's
    defaults (no watchlist, no scan), and then BROADER marks a scanning replay (0013 set it
    for strategies that used the scan; a scan's pool was the broader one). An older one
    watched its strategy's watchlists (none picked: none), which 0014 dropped, so it gets no
    watchlists: a scanning one is scan-only, as it ran."""
    wl_all, wl_ids, scan_on, markets, top_n = acc
    if wl_all or wl_ids or scan_on:
        choice = {"watchlists_all": bool(wl_all), "watchlist_ids": wl_ids,
                  "scan_on": bool(scan_on), "scan_markets": markets, "scan_top_n": top_n}
    else:
        scanned = stocks == "BROADER"
        own = [m for m in _MARKETS if m in (defn.get("markets") or _MARKETS)] or _MARKETS
        choice = {"watchlists_all": False, "watchlist_ids": [], "scan_on": scanned,
                  "scan_markets": own if scanned else _MARKETS,
                  "scan_top_n": _DAY_TOP_N if scanned else 10}
    # BROADER with the scan was the scan's pool, which every scan now uses; without it, the
    # starter list was watched: the broader list.
    return {**choice, "broader": stocks == "BROADER" and not choice["scan_on"]}


def upgrade() -> None:
    with op.batch_alter_table("day_replays") as b:
        b.add_column(sa.Column("watchlists_all", sa.Boolean(), nullable=False,
                               server_default=sa.true()))
        b.add_column(sa.Column("watchlist_ids", sa.JSON(), nullable=False, server_default="[]"))
        b.add_column(sa.Column("scan_on", sa.Boolean(), nullable=False,
                               server_default=sa.false()))
        b.add_column(sa.Column("scan_markets", sa.JSON(), nullable=False,
                               server_default='["US","CA"]'))
        b.add_column(sa.Column("scan_top_n", sa.Integer(), nullable=False,
                               server_default="10"))
        b.add_column(sa.Column("broader", sa.Boolean(), nullable=False,
                               server_default=sa.false()))
    conn = op.get_bind()
    # Investment replays: STRATEGY bought every watchlist's stocks (kept in their definition
    # as the stock ids they used); BROADER also the starter list.
    conn.execute(sa.text("UPDATE day_replays SET watchlists_all = 1,"
                         " broader = (stocks = 'BROADER') WHERE kind = 'INVESTING'"))
    rows = conn.execute(sa.text(
        "SELECT r.id, r.stocks, a.watchlists_all, a.watchlist_ids, a.scan_on, a.scan_markets,"
        " a.scan_top_n, s.definition FROM day_replays r"
        " LEFT JOIN accounts a ON a.id = r.account_id"
        " LEFT JOIN strategies s ON s.id = r.strategy_id WHERE r.kind = 'DAY'")).all()
    for rid, stocks, wl_all, wl_ids, scan_on, markets, top_n, defn in rows:
        acc = (wl_all, json.loads(wl_ids or "[]"), scan_on,
               json.loads(markets or "null") or _MARKETS, top_n or _DAY_TOP_N)
        c = _day_choice(stocks, acc, json.loads(defn or "{}"))
        conn.execute(sa.text(
            "UPDATE day_replays SET watchlists_all = :watchlists_all,"
            " watchlist_ids = :watchlist_ids, scan_on = :scan_on, scan_markets = :scan_markets,"
            " scan_top_n = :scan_top_n, broader = :broader WHERE id = :id"),
            {**c, "watchlist_ids": json.dumps(c["watchlist_ids"]),
             "scan_markets": json.dumps(c["scan_markets"]), "id": rid})


def downgrade() -> None:
    """Best effort: `stocks` is BROADER for the broader list and for day replays that scan
    (their pool was the broader one), else STRATEGY; the new columns are dropped."""
    op.execute("UPDATE day_replays SET stocks = CASE WHEN broader OR (kind = 'DAY' AND scan_on)"
               " THEN 'BROADER' ELSE 'STRATEGY' END")
    with op.batch_alter_table("day_replays") as b:
        b.drop_column("broader")
        b.drop_column("scan_top_n")
        b.drop_column("scan_markets")
        b.drop_column("scan_on")
        b.drop_column("watchlist_ids")
        b.drop_column("watchlists_all")
