"""transactions.mirror_key/mirror_role, draft_transactions.mirror_transaction_id: the mirror pair (ADR-0039)

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-03

"""

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # The two halves of a mirrored pair carry the same key, each in its own
    # Account's ledger. It is a value, not a reference: deleting one half or
    # a Restore leaves the other half's key in place, so the later ticket
    # that proposes edits and deletions (issue #147) can still find it.
    # `mirror_role` says which half a row is: the one recorded by hand
    # (`origin`) or the Approved mirror (`twin`), never mirrored back.
    op.add_column(
        "transactions", sa.Column("mirror_key", sa.String(length=32), nullable=True)
    )
    op.add_column(
        "transactions", sa.Column("mirror_role", sa.String(length=10), nullable=True)
    )
    op.create_index(op.f("ix_transactions_mirror_key"), "transactions", ["mirror_key"])
    # A mirrored Draft points at the Transaction it mirrors, in another
    # Account's ledger. CASCADE: a proposal about a Transaction that is
    # gone is nothing, whether it was deleted, replaced by a Restore or
    # went with its Account.
    op.add_column(
        "draft_transactions",
        sa.Column("mirror_transaction_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_draft_transactions_mirror_transaction_id"),
        "draft_transactions",
        "transactions",
        ["mirror_transaction_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        op.f("ix_draft_transactions_mirror_transaction_id"),
        "draft_transactions",
        ["mirror_transaction_id"],
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_draft_transactions_mirror_transaction_id"),
        table_name="draft_transactions",
    )
    op.drop_constraint(
        op.f("fk_draft_transactions_mirror_transaction_id"),
        "draft_transactions",
        type_="foreignkey",
    )
    op.drop_column("draft_transactions", "mirror_transaction_id")
    op.drop_index(op.f("ix_transactions_mirror_key"), table_name="transactions")
    op.drop_column("transactions", "mirror_role")
    op.drop_column("transactions", "mirror_key")
