"""member_links: a link with no Wallet, the question a Restore leaves open (ADR-0037)

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-03

"""

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # A Restore replaces every Wallet of the Account (ADR-0030). A Member
    # whose name no restored Contact Wallet holds must be asked about, never
    # given a Wallet silently (issue #150): its link stays, with no Wallet.
    op.alter_column(
        "member_links", "wallet_id", existing_type=sa.Integer(), nullable=True
    )


def downgrade() -> None:
    op.execute("DELETE FROM member_links WHERE wallet_id IS NULL")
    op.alter_column(
        "member_links", "wallet_id", existing_type=sa.Integer(), nullable=False
    )
