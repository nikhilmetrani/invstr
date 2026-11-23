"""Claude attribution: created_by and reason on strategies, orders, positions

Revision ID: 0008
Revises: 0007
"""
import sqlalchemy as sa

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

TABLES = ("strategies", "orders", "positions")


def upgrade() -> None:
    for t in TABLES:
        op.add_column(t, sa.Column("created_by", sa.String(), nullable=True))
        op.add_column(t, sa.Column("reason", sa.String(), nullable=True))


def downgrade() -> None:
    for t in TABLES:
        with op.batch_alter_table(t) as b:
            b.drop_column("reason")
            b.drop_column("created_by")
