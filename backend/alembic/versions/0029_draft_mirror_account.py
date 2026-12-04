"""draft_transactions.mirror_account_id: who proposed a mirrored Draft (issue #147)

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-04

"""

import sqlalchemy as sa
from alembic import op

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # The Account on the other side of a mirrored Draft: the one that
    # recorded, edited or deleted the Transaction it follows. A removal
    # (issue #147) follows a Transaction that is gone, so
    # `mirror_transaction_id` cannot say whose it was — and the Draft must
    # still go when the two Accounts stop sharing a Group, or when that
    # Account is deleted (CASCADE): it has no Discard, and nobody would be
    # left to withdraw it.
    op.add_column(
        "draft_transactions",
        sa.Column("mirror_account_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_draft_transactions_mirror_account_id"),
        "draft_transactions",
        "accounts",
        ["mirror_account_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        op.f("ix_draft_transactions_mirror_account_id"),
        "draft_transactions",
        ["mirror_account_id"],
    )
    # Every mirrored Draft written so far points at the Transaction it
    # mirrors: its Account is the one that proposed it.
    op.execute(
        """
        UPDATE draft_transactions AS draft
        SET mirror_account_id = mirrored.account_id
        FROM transactions AS mirrored
        WHERE mirrored.id = draft.mirror_transaction_id
        """
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_draft_transactions_mirror_account_id"),
        table_name="draft_transactions",
    )
    op.drop_constraint(
        op.f("fk_draft_transactions_mirror_account_id"),
        "draft_transactions",
        type_="foreignkey",
    )
    op.drop_column("draft_transactions", "mirror_account_id")
