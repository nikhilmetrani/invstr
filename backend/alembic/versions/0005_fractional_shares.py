"""Fractional shares: positions, orders and trades keep shares as exact decimal TEXT

Whole-share counts become their decimal text ("10"); new values have up to 4 decimal
places. Downgrade truncates fractions back to whole shares.

Revision ID: 0005
Revises: 0004
"""
import sqlalchemy as sa

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

TABLES = ("positions", "orders", "trades")


def upgrade() -> None:
    for t in TABLES:
        with op.batch_alter_table(t) as b:
            b.alter_column("shares", existing_type=sa.Integer(), type_=sa.String(),
                           existing_nullable=False)
        op.execute(f"UPDATE {t} SET shares = CAST(shares AS TEXT)")


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"UPDATE {t} SET shares = CAST(CAST(shares AS REAL) AS INTEGER)")
        with op.batch_alter_table(t) as b:
            b.alter_column("shares", existing_type=sa.String(), type_=sa.Integer(),
                           existing_nullable=False)
