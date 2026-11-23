"""Day trading: account and strategy kinds, day settings, intraday tables

Revision ID: 0010
Revises: 0009
"""
import sqlalchemy as sa

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("accounts") as b:
        b.add_column(sa.Column("kind", sa.String(), nullable=False, server_default="INVESTING"))
    with op.batch_alter_table("strategies") as b:
        b.add_column(sa.Column("kind", sa.String(), nullable=False, server_default="INVESTING"))
    with op.batch_alter_table("positions") as b:
        b.add_column(sa.Column("target_price", sa.String(), nullable=True))
        b.add_column(sa.Column("opened_at", sa.DateTime(), nullable=True))
    with op.batch_alter_table("trades") as b:
        b.add_column(sa.Column("filled_at", sa.DateTime(), nullable=True))

    op.create_table(
        "day_account_settings",
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("accounts.id"), primary_key=True),
        sa.Column("max_daily_loss_kind", sa.String(), nullable=False, server_default="PCT"),
        sa.Column("max_daily_loss_value", sa.String(), nullable=False, server_default="2"),
        sa.Column("also_sell_on_loss_limit", sa.Boolean(), nullable=False,
                  server_default=sa.false()),
        sa.Column("max_trades_per_day", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("max_open_positions", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("max_position_pct", sa.String(), nullable=False, server_default="25"),
        sa.Column("no_buys_after", sa.String(), nullable=False, server_default="15:30"),
        sa.Column("slippage_pct", sa.String(), nullable=False, server_default="0.05"),
        sa.Column("sell_at_close", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sell_at_close_from", sa.Date(), nullable=True),
    )
    op.create_table(
        "intraday_bars",
        sa.Column("symbol_id", sa.Integer(), sa.ForeignKey("symbols.id"), primary_key=True),
        sa.Column("ts", sa.DateTime(), primary_key=True),
        sa.Column("open", sa.Float(), nullable=False),
        sa.Column("high", sa.Float(), nullable=False),
        sa.Column("low", sa.Float(), nullable=False),
        sa.Column("close", sa.Float(), nullable=False),
        sa.Column("volume", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(), nullable=False),
    )
    op.create_table(
        "day_orders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("strategy_id", sa.Integer(), sa.ForeignKey("strategies.id"), nullable=True),
        sa.Column("symbol_id", sa.Integer(), sa.ForeignKey("symbols.id"), nullable=False),
        sa.Column("side", sa.String(), nullable=False),
        sa.Column("shares", sa.String(), nullable=False),
        sa.Column("order_type", sa.String(), nullable=False),
        sa.Column("limit_price", sa.String(), nullable=True),
        sa.Column("stop", sa.JSON(), nullable=True),
        sa.Column("target", sa.JSON(), nullable=True),
        sa.Column("position_id", sa.Integer(), sa.ForeignKey("positions.id"), nullable=True),
        sa.Column("status", sa.String(), nullable=False, server_default="PENDING"),
        sa.Column("placed_at", sa.DateTime(), nullable=False),
        sa.Column("fill_after", sa.DateTime(), nullable=False),
        sa.Column("filled_at", sa.DateTime(), nullable=True),
        sa.Column("trade_id", sa.Integer(), sa.ForeignKey("trades.id"), nullable=True),
        sa.Column("created_by", sa.String(), nullable=True),
        sa.Column("note", sa.String(), nullable=False, server_default=""),
    )
    op.create_table(
        "day_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ts", sa.DateTime(), nullable=False),
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("accounts.id"), nullable=True),
        sa.Column("strategy_id", sa.Integer(), sa.ForeignKey("strategies.id"), nullable=True),
        sa.Column("symbol_id", sa.Integer(), sa.ForeignKey("symbols.id"), nullable=True),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("text", sa.String(), nullable=False),
    )
    op.create_table(
        "day_scans",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("market", sa.String(), nullable=False),
        sa.Column("symbol_id", sa.Integer(), sa.ForeignKey("symbols.id"), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("gap_pct", sa.Float(), nullable=True),
        sa.Column("rel_volume", sa.Float(), nullable=True),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("reason", sa.String(), nullable=False, server_default=""),
    )
    op.create_table(
        "day_replays",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("strategy_id", sa.Integer(), sa.ForeignKey("strategies.id"), nullable=False),
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("days", sa.Integer(), nullable=False),
        sa.Column("start", sa.Date(), nullable=False),
        sa.Column("end", sa.Date(), nullable=False),
        sa.Column("status", sa.String(), nullable=False, server_default="QUEUED"),
        sa.Column("progress", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("message", sa.String(), nullable=False, server_default=""),
        sa.Column("source_note", sa.String(), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(), nullable=True),
        sa.Column("reason", sa.String(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    for t in ("day_replays", "day_scans", "day_events", "day_orders", "intraday_bars",
              "day_account_settings"):
        op.drop_table(t)
    with op.batch_alter_table("trades") as b:
        b.drop_column("filled_at")
    with op.batch_alter_table("positions") as b:
        b.drop_column("opened_at")
        b.drop_column("target_price")
    with op.batch_alter_table("strategies") as b:
        b.drop_column("kind")
    with op.batch_alter_table("accounts") as b:
        b.drop_column("kind")
