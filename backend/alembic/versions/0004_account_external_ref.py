"""accounts.external_ref: the real account an account was imported from

Lets a Wealthsimple file with several accounts find the paper account each one was
imported into before, so a second import replaces it instead of creating a duplicate.

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("accounts") as b:
        b.add_column(sa.Column("external_ref", sa.String(), nullable=True))
        b.create_unique_constraint("uq_accounts_external_ref", ["external_ref"])


def downgrade() -> None:
    with op.batch_alter_table("accounts") as b:
        b.drop_constraint("uq_accounts_external_ref", type_="unique")
        b.drop_column("external_ref")
