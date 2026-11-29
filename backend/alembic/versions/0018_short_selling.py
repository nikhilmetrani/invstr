"""Short selling: position direction and collateral, short account settings, scan side

Revision ID: 0018
Revises: 0017
"""
import sqlalchemy as sa

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

_BUY = ["run_date", "strategy_id", "symbol_id"]
_SELL = ["run_date", "strategy_id", "position_id"]


def _indexes(open_buy: str, close_sell: str, replay_null: str, replay_set: str) -> None:
    op.create_index("uq_signals_buy", "signals", _BUY, unique=True,
                    sqlite_where=sa.text(f"{open_buy} AND {replay_null}"))
    op.create_index("uq_signals_sell", "signals", _SELL, unique=True,
                    sqlite_where=sa.text(f"{close_sell} AND {replay_null}"))
    op.create_index("uq_replay_signals_buy", "signals", ["replay_id", *_BUY], unique=True,
                    sqlite_where=sa.text(f"{open_buy} AND {replay_set}"))
    op.create_index("uq_replay_signals_sell", "signals", ["replay_id", *_SELL], unique=True,
                    sqlite_where=sa.text(f"{close_sell} AND {replay_set}"))


def _drop_indexes() -> None:
    for name in ("uq_replay_signals_sell", "uq_replay_signals_buy",
                 "uq_signals_sell", "uq_signals_buy"):
        op.drop_index(name, "signals")


def upgrade() -> None:
    with op.batch_alter_table("positions") as b:
        b.add_column(sa.Column("direction", sa.String(), nullable=False, server_default="LONG"))
        b.add_column(sa.Column("collateral", sa.String(), nullable=True))
    with op.batch_alter_table("cash_entries") as b:
        b.add_column(sa.Column("position_id", sa.Integer(), sa.ForeignKey(
            "positions.id", name="fk_cash_entries_position_id"), nullable=True))
    with op.batch_alter_table("orders") as b:
        b.add_column(sa.Column("trigger", sa.String(), nullable=True))
    with op.batch_alter_table("accounts") as b:
        b.add_column(sa.Column("short_enabled", sa.Boolean(), nullable=False,
                               server_default=sa.false()))
        b.add_column(sa.Column("short_margin_pct", sa.String(), nullable=False,
                               server_default="50"))
        b.add_column(sa.Column("borrow_fee_pct", sa.String(), nullable=False,
                               server_default="3.0"))
        b.add_column(sa.Column("short_stop_pct", sa.String(), nullable=False,
                               server_default="10"))
        b.add_column(sa.Column("max_short_pct", sa.String(), nullable=True,
                               server_default="30"))
    with op.batch_alter_table("day_scans") as b:
        b.add_column(sa.Column("side", sa.String(), nullable=False, server_default="UP"))
    _drop_indexes()
    _indexes("side IN ('BUY','SHORT')", "side IN ('SELL','COVER')",
             "replay_id IS NULL", "replay_id IS NOT NULL")


def downgrade() -> None:
    _drop_indexes()
    # Short rows have no meaning before this revision.
    op.execute("DELETE FROM signal_actions WHERE signal_id IN"
               " (SELECT id FROM signals WHERE side IN ('SHORT','COVER'))")
    op.execute("UPDATE orders SET signal_id = NULL WHERE signal_id IN"
               " (SELECT id FROM signals WHERE side IN ('SHORT','COVER'))")
    op.execute("DELETE FROM signals WHERE side IN ('SHORT','COVER')")
    _indexes("side = 'BUY'", "side = 'SELL'", "replay_id IS NULL", "replay_id IS NOT NULL")
    with op.batch_alter_table("day_scans") as b:
        b.drop_column("side")
    with op.batch_alter_table("accounts") as b:
        for c in ("max_short_pct", "short_stop_pct", "borrow_fee_pct", "short_margin_pct",
                  "short_enabled"):
            b.drop_column(c)
    with op.batch_alter_table("orders") as b:
        b.drop_column("trigger")
    with op.batch_alter_table("cash_entries") as b:
        b.drop_column("position_id")
    with op.batch_alter_table("positions") as b:
        b.drop_column("collateral")
        b.drop_column("direction")
