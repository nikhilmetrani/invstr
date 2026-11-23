"""Day orders: the trade reason a sell order fills with (MANUAL, RULE or LIMIT)

Revision ID: 0011
Revises: 0010
"""
import sqlalchemy as sa

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("day_orders") as b:
        b.add_column(sa.Column("reason", sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("day_orders") as b:
        b.drop_column("reason")
