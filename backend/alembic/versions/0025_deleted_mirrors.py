"""deleted mirrors: the key and link a deleted mirrored Transaction held, for its Undo (issue #152)

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-04

"""

import sqlalchemy as sa
from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # An Undo trusts the mirror key a client sends back only when the
    # server recorded it for that deleted Transaction, over the link the
    # Contact Wallet still carries. Each row goes with its Account and
    # with its link: a later link between the same two people is a new
    # one and mirrors nothing recorded before it.
    op.create_table(
        "deleted_mirrors",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "account_id",
            sa.Integer(),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("transaction_id", sa.Integer(), nullable=False),
        sa.Column("mirror_key", sa.String(length=32), nullable=False),
        sa.Column(
            "contact_link_id",
            sa.Integer(),
            sa.ForeignKey("contact_links.id", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    op.create_index("ix_deleted_mirrors_account_id", "deleted_mirrors", ["account_id"])
    op.create_index(
        "ix_deleted_mirrors_transaction_id", "deleted_mirrors", ["transaction_id"]
    )
    op.create_index(
        "ix_deleted_mirrors_contact_link_id", "deleted_mirrors", ["contact_link_id"]
    )


def downgrade() -> None:
    op.drop_table("deleted_mirrors")
