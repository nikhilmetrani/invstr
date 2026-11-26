"""Outside cache: Yahoo company, analyst, news and related data per stock

Revision ID: 0017
Revises: 0016
"""
import sqlalchemy as sa

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "outside_cache",
        sa.Column("symbol_id", sa.Integer(), sa.ForeignKey("symbols.id"), primary_key=True),
        sa.Column("part", sa.String(), primary_key=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("outside_cache")
