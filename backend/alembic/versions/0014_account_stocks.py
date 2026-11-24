"""Accounts choose their stocks: watchlists and morning scan move from strategies to accounts

Revision ID: 0014
Revises: 0013
"""
import json
import math

import sqlalchemy as sa

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

_MARKETS = ["US", "CA"]
_DAY_TOP_N = 20  # a day definition without top_n used 20


def _assigned(conn) -> dict[int, list[tuple[str, list, dict]]]:
    """Account id -> (kind, watchlist ids, definition) of each strategy assigned to it."""
    out: dict[int, list] = {}
    for aid, kind, lists, defn in conn.execute(sa.text(
            "SELECT a.account_id, s.kind, s.watchlist_ids, s.definition"
            " FROM account_strategies a JOIN strategies s ON s.id = a.strategy_id"
            " ORDER BY a.account_id, s.id")):
        out.setdefault(aid, []).append(
            (kind, json.loads(lists or "[]"), json.loads(defn or "{}")))
    return out


def _union(lists) -> list[int]:
    return list(dict.fromkeys(i for ids in lists for i in ids))


def _investing(strategies) -> dict:
    lists = [ids for _, ids, _ in strategies]
    return {"watchlists_all": not lists or any(not ids for ids in lists),
            "watchlist_ids": _union(lists), "scan_on": False,
            "scan_markets": _MARKETS, "scan_top_n": 10}


def _day(strategies) -> dict:
    day = [(ids, d) for kind, ids, d in strategies if kind == "DAY"]
    scanning = [d for _, d in day if d.get("use_scan", True)]
    markets = {m for d in scanning for m in d.get("markets", _MARKETS)}
    scan_markets = [m for m in _MARKETS if m in markets] or _MARKETS
    # top_n was across markets; scan_top_n is per market, so split it to keep the total
    top_n = max((d.get("top_n", _DAY_TOP_N) for d in scanning), default=10)
    return {"watchlists_all": False, "watchlist_ids": _union(ids for ids, _ in day),
            "scan_on": bool(scanning), "scan_markets": scan_markets,
            "scan_top_n": max(1, math.ceil(top_n / len(scan_markets)))}


def upgrade() -> None:
    with op.batch_alter_table("accounts") as b:
        b.add_column(sa.Column("watchlists_all", sa.Boolean(), nullable=False,
                               server_default=sa.false()))
        b.add_column(sa.Column("watchlist_ids", sa.JSON(), nullable=False, server_default="[]"))
        b.add_column(sa.Column("scan_on", sa.Boolean(), nullable=False,
                               server_default=sa.false()))
        b.add_column(sa.Column("scan_markets", sa.JSON(), nullable=False,
                               server_default='["US","CA"]'))
        b.add_column(sa.Column("scan_top_n", sa.Integer(), nullable=False,
                               server_default="10"))
    conn = op.get_bind()
    assigned = _assigned(conn)
    # REPLAY accounts keep the defaults; their replays hold what they used.
    for aid, kind in conn.execute(sa.text(
            "SELECT id, kind FROM accounts WHERE kind IN ('INVESTING', 'DAY')")).all():
        mine = assigned.get(aid, [])
        values = _investing(mine) if kind == "INVESTING" else _day(mine)
        conn.execute(sa.text(
            "UPDATE accounts SET watchlists_all = :watchlists_all,"
            " watchlist_ids = :watchlist_ids, scan_on = :scan_on,"
            " scan_markets = :scan_markets, scan_top_n = :scan_top_n WHERE id = :id"),
            {**values, "watchlist_ids": json.dumps(values["watchlist_ids"]),
             "scan_markets": json.dumps(values["scan_markets"]), "id": aid})
    op.execute("UPDATE strategies SET definition = json_remove(definition, '$.use_scan',"
               " '$.top_n') WHERE kind = 'DAY'")
    with op.batch_alter_table("strategies") as b:
        b.drop_column("watchlist_ids")


def downgrade() -> None:
    """Best effort: strategies get their column back empty, and day definitions get use_scan and
    top_n from the DAY accounts they are assigned to (any account scanning; the largest total,
    picks per market times markets)."""
    with op.batch_alter_table("strategies") as b:
        b.add_column(sa.Column("watchlist_ids", sa.JSON(), nullable=False, server_default="[]"))
    conn = op.get_bind()
    scans: dict[int, list[tuple[bool, int]]] = {}
    for sid, on, top_n, markets in conn.execute(sa.text(
            "SELECT a.strategy_id, c.scan_on, c.scan_top_n, c.scan_markets"
            " FROM account_strategies a"
            " JOIN accounts c ON c.id = a.account_id WHERE c.kind = 'DAY'")):
        scans.setdefault(sid, []).append(
            (bool(on), top_n * max(1, len(json.loads(markets or "[]")))))
    for sid, defn in conn.execute(sa.text(
            "SELECT id, definition FROM strategies WHERE kind = 'DAY'")).all():
        mine = scans.get(sid, [])
        d = json.loads(defn or "{}")
        d["use_scan"] = any(on for on, _ in mine) if mine else True
        d["top_n"] = max((n for on, n in mine if on), default=_DAY_TOP_N)
        conn.execute(sa.text("UPDATE strategies SET definition = :d WHERE id = :id"),
                     {"d": json.dumps(d), "id": sid})
    with op.batch_alter_table("accounts") as b:
        b.drop_column("scan_top_n")
        b.drop_column("scan_markets")
        b.drop_column("scan_on")
        b.drop_column("watchlist_ids")
        b.drop_column("watchlists_all")
