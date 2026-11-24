"""Replays: step progress, stop requests, and stored daily prices for ranking stocks in play

Revision ID: 0012
Revises: 0011
"""
import sqlalchemy as sa

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("day_replays") as b:
        b.add_column(sa.Column("step_done", sa.Integer(), nullable=True))
        b.add_column(sa.Column("step_total", sa.Integer(), nullable=True))
        b.add_column(sa.Column("step_started_at", sa.DateTime(), nullable=True))
        b.add_column(sa.Column("stop_requested", sa.Boolean(), nullable=False,
                               server_default=sa.false()))
    op.create_table(
        "day_daily_bars",
        sa.Column("symbol_id", sa.Integer(), sa.ForeignKey("symbols.id"), primary_key=True),
        sa.Column("date", sa.Date(), primary_key=True),
        sa.Column("open", sa.Float(), nullable=False),
        sa.Column("close", sa.Float(), nullable=False),
        sa.Column("volume", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("day_daily_bars")
    with op.batch_alter_table("day_replays") as b:
        b.drop_column("stop_requested")
        b.drop_column("step_started_at")
        b.drop_column("step_total")
        b.drop_column("step_done")
