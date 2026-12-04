"""shared_expenses.payer_member_id: a deleted Shared Expense may forget who paid (issue #143)

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-04

"""

import sqlalchemy as sa
from alembic import op

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # A deleted Shared Expense appears in the Group for nobody, so it must
    # not keep a Member from being removed. Its row stays — Accounts that
    # Approved it still hold Transactions and removal Drafts pointing at it
    # — and loses its payer when that Member goes. A live one always has a
    # payer: the reference still refuses the Member's delete, and the check
    # says the rest.
    op.alter_column(
        "shared_expenses", "payer_member_id", existing_type=sa.Integer(), nullable=True
    )
    op.create_check_constraint(
        "ck_shared_expenses_live_has_payer",
        "shared_expenses",
        "payer_member_id IS NOT NULL OR deleted_at IS NOT NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_shared_expenses_live_has_payer", "shared_expenses", type_="check"
    )
    # A deleted Shared Expense that forgot its payer cannot get one back,
    # and nothing reads it: it goes, with the Drafts that would remove its
    # Transactions (they become ordinary ones).
    op.execute("DELETE FROM shared_expenses WHERE payer_member_id IS NULL")
    op.alter_column(
        "shared_expenses", "payer_member_id", existing_type=sa.Integer(), nullable=False
    )
