"""trades.avg_cost: the position's average cost at each sell

Partial sells round their realized P&L per trade; with the cost recorded, each sell can
book the cent difference of the position's cumulative unrounded gain, so a series of
partial sells sums exactly to one full sell.

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("trades") as b:
        b.add_column(sa.Column("avg_cost", sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("trades") as b:
        b.drop_column("avg_cost")
