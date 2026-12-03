"""draft_transactions.contact_member_id: the Member a bundle line's Contact Wallet stands for (issue #142)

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
    # A payer's bundle has a Transfer per other Member (ADR-0039): each
    # line must remember whose Contact Wallet it is for, because the Wallet
    # itself may be missing — an unanswered "same person?", a Restore — and
    # is filled in when the Account names it. None is the payer's own
    # Expense, on a Wallet chosen at Approve.
    op.add_column(
        "draft_transactions",
        sa.Column("contact_member_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_draft_transactions_contact_member_id"),
        "draft_transactions",
        "group_members",
        ["contact_member_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        op.f("ix_draft_transactions_contact_member_id"),
        "draft_transactions",
        ["contact_member_id"],
    )
    # Until now every Draft from a Shared Expense was the one Expense on
    # the paying Member's Contact Wallet.
    op.execute(
        """
        UPDATE draft_transactions AS draft
        SET contact_member_id = shared_expenses.payer_member_id
        FROM shared_expenses
        WHERE draft.shared_expense_id = shared_expenses.id
        """
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_draft_transactions_contact_member_id"),
        table_name="draft_transactions",
    )
    op.drop_constraint(
        op.f("fk_draft_transactions_contact_member_id"),
        "draft_transactions",
        type_="foreignkey",
    )
    op.drop_column("draft_transactions", "contact_member_id")
