"""Strategies: watchlist links, archive flag, created_at; accounts.auto_trade

Revision ID: 0006
Revises: 0005
"""
import sqlalchemy as sa

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("strategies") as b:
        b.add_column(sa.Column("watchlist_ids", sa.JSON(), nullable=False, server_default="[]"))
        b.add_column(sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()))
        b.add_column(sa.Column("created_at", sa.DateTime(), nullable=True))
    op.execute("UPDATE strategies SET created_at = CURRENT_TIMESTAMP")
    with op.batch_alter_table("accounts") as b:
        b.add_column(sa.Column("auto_trade", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("accounts") as b:
        b.drop_column("auto_trade")
    with op.batch_alter_table("strategies") as b:
        b.drop_column("created_at")
        b.drop_column("archived")
        b.drop_column("watchlist_ids")
