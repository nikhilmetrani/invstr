"""Investment replays: replay settings on day_replays, replay-scoped signals

Revision ID: 0013
Revises: 0012
"""
import sqlalchemy as sa

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

_BUY = ["run_date", "strategy_id", "symbol_id"]
_SELL = ["run_date", "strategy_id", "position_id"]


def upgrade() -> None:
    with op.batch_alter_table("day_replays") as b:
        b.add_column(sa.Column("kind", sa.String(), nullable=False, server_default="DAY"))
        b.add_column(sa.Column("stocks", sa.String(), nullable=False, server_default="STRATEGY"))
        b.add_column(sa.Column("definition", sa.JSON(), nullable=True))
        b.add_column(sa.Column("months", sa.Integer(), nullable=True))
        b.add_column(sa.Column("cash_cad", sa.String(), nullable=True))
        b.add_column(sa.Column("cash_usd", sa.String(), nullable=True))
    # Day replays of a strategy that uses the scan ran over the broader list.
    op.execute("UPDATE day_replays SET stocks = 'BROADER' WHERE strategy_id IN"
               " (SELECT id FROM strategies WHERE json_extract(definition, '$.use_scan'))")
    op.drop_index("uq_signals_buy", "signals")
    op.drop_index("uq_signals_sell", "signals")
    with op.batch_alter_table("signals") as b:
        b.add_column(sa.Column("replay_id", sa.Integer(), sa.ForeignKey(
            "day_replays.id", name="fk_signals_replay_id"), nullable=True))
    op.create_index("uq_signals_buy", "signals", _BUY, unique=True,
                    sqlite_where=sa.text("side = 'BUY' AND replay_id IS NULL"))
    op.create_index("uq_signals_sell", "signals", _SELL, unique=True,
                    sqlite_where=sa.text("side = 'SELL' AND replay_id IS NULL"))
    op.create_index("uq_replay_signals_buy", "signals", ["replay_id", *_BUY], unique=True,
                    sqlite_where=sa.text("side = 'BUY' AND replay_id IS NOT NULL"))
    op.create_index("uq_replay_signals_sell", "signals", ["replay_id", *_SELL], unique=True,
                    sqlite_where=sa.text("side = 'SELL' AND replay_id IS NOT NULL"))


def downgrade() -> None:
    op.drop_index("uq_replay_signals_sell", "signals")
    op.drop_index("uq_replay_signals_buy", "signals")
    op.drop_index("uq_signals_sell", "signals")
    op.drop_index("uq_signals_buy", "signals")
    op.execute("DELETE FROM signal_actions WHERE signal_id IN"
               " (SELECT id FROM signals WHERE replay_id IS NOT NULL)")
    op.execute("UPDATE orders SET signal_id = NULL WHERE signal_id IN"
               " (SELECT id FROM signals WHERE replay_id IS NOT NULL)")
    op.execute("DELETE FROM signals WHERE replay_id IS NOT NULL")
    with op.batch_alter_table("signals") as b:
        b.drop_column("replay_id")
    op.create_index("uq_signals_buy", "signals", _BUY, unique=True,
                    sqlite_where=sa.text("side = 'BUY'"))
    op.create_index("uq_signals_sell", "signals", _SELL, unique=True,
                    sqlite_where=sa.text("side = 'SELL'"))
    with op.batch_alter_table("day_replays") as b:
        b.drop_column("cash_usd")
        b.drop_column("cash_cad")
        b.drop_column("months")
        b.drop_column("definition")
        b.drop_column("stocks")
        b.drop_column("kind")
