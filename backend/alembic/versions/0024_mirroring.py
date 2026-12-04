"""mirroring: a Draft's origin, purpose, bundle key and ties; a Transaction's mirror pair (ADR-0039, ADR-0040)

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-04

"""

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # The two halves of a mirrored pair carry the same key, each in its own
    # Account's ledger (issue #156). It is a value, not a reference:
    # deleting one half leaves the other's key in place. `mirror_role` says
    # which half a row is: the one its Account recorded (`origin`) or the
    # Approved mirror (`twin`), never mirrored back.
    op.add_column(
        "transactions", sa.Column("mirror_key", sa.String(length=32), nullable=True)
    )
    op.add_column(
        "transactions", sa.Column("mirror_role", sa.String(length=10), nullable=True)
    )
    op.create_index("ix_transactions_mirror_key", "transactions", ["mirror_key"])
    # The Contact link the pair runs over. SET NULL: when the link ends the
    # Transaction stays, as an ordinary one (ADR-0040).
    op.add_column(
        "transactions", sa.Column("mirror_link_id", sa.Integer(), nullable=True)
    )
    op.create_foreign_key(
        "fk_transactions_mirror_link_id",
        "transactions",
        "contact_links",
        ["mirror_link_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_transactions_mirror_link_id", "transactions", ["mirror_link_id"]
    )

    # Every Draft written so far is the Assistant's, proposing something new.
    op.add_column(
        "draft_transactions",
        sa.Column(
            "origin", sa.String(length=20), nullable=False, server_default="assistant"
        ),
    )
    op.add_column(
        "draft_transactions",
        sa.Column(
            "purpose", sa.String(length=20), nullable=False, server_default="new"
        ),
    )
    op.add_column(
        "draft_transactions",
        sa.Column("bundle_key", sa.String(length=64), nullable=True),
    )
    op.create_index(
        "ix_draft_transactions_bundle_key", "draft_transactions", ["bundle_key"]
    )
    # A mirrored Draft points at the Transaction it mirrors, in another
    # Account's ledger, and at the Contact link it came over. CASCADE on
    # both: a proposal about a Transaction that is gone is nothing, and a
    # Draft with no Discard must not outlive the link — however it ends,
    # and in both directions.
    op.add_column(
        "draft_transactions",
        sa.Column("mirror_transaction_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_draft_transactions_mirror_transaction_id",
        "draft_transactions",
        "transactions",
        ["mirror_transaction_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_draft_transactions_mirror_transaction_id",
        "draft_transactions",
        ["mirror_transaction_id"],
    )
    op.add_column(
        "draft_transactions",
        sa.Column("contact_link_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_draft_transactions_contact_link_id",
        "draft_transactions",
        "contact_links",
        ["contact_link_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_draft_transactions_contact_link_id",
        "draft_transactions",
        ["contact_link_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_draft_transactions_contact_link_id", table_name="draft_transactions"
    )
    op.drop_constraint(
        "fk_draft_transactions_contact_link_id",
        "draft_transactions",
        type_="foreignkey",
    )
    op.drop_column("draft_transactions", "contact_link_id")
    op.drop_index(
        "ix_draft_transactions_mirror_transaction_id", table_name="draft_transactions"
    )
    op.drop_constraint(
        "fk_draft_transactions_mirror_transaction_id",
        "draft_transactions",
        type_="foreignkey",
    )
    op.drop_column("draft_transactions", "mirror_transaction_id")
    op.drop_index("ix_draft_transactions_bundle_key", table_name="draft_transactions")
    op.drop_column("draft_transactions", "bundle_key")
    op.drop_column("draft_transactions", "purpose")
    op.drop_column("draft_transactions", "origin")
    op.drop_index("ix_transactions_mirror_link_id", table_name="transactions")
    op.drop_constraint(
        "fk_transactions_mirror_link_id", "transactions", type_="foreignkey"
    )
    op.drop_column("transactions", "mirror_link_id")
    op.drop_index("ix_transactions_mirror_key", table_name="transactions")
    op.drop_column("transactions", "mirror_role")
    op.drop_column("transactions", "mirror_key")
