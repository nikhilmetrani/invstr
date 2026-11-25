"""Research notes: what Claude found out about a stock

Revision ID: 0016
Revises: 0015
"""
import sqlalchemy as sa

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "research_notes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("symbol_id", sa.Integer(), sa.ForeignKey("symbols.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("stance", sa.String(), nullable=False),
        sa.Column("summary", sa.String(), nullable=False),
        sa.Column("key_dates", sa.JSON(), nullable=False),
        sa.Column("risks", sa.JSON(), nullable=False),
        sa.Column("sources", sa.JSON(), nullable=False),
        sa.Column("context", sa.String(), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(), nullable=False, server_default="claude"),
        sa.Column("reason", sa.String(), nullable=False, server_default=""),
    )
    op.create_index("ix_research_notes_symbol_id", "research_notes", ["symbol_id"])


def downgrade() -> None:
    op.drop_index("ix_research_notes_symbol_id", table_name="research_notes")
    op.drop_table("research_notes")
