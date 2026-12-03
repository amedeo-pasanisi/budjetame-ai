"""shared_expenses, shared_expense_shares; the origin of a Draft and of a Transaction (ADR-0039)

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
    # A Shared Expense is shared data, owned by no Account (ADR-0037). The
    # paying Member cannot go while it exists (no ON DELETE); who entered
    # and who last changed it are Members too, emptied if one is removed.
    # `deleted_at` is the soft delete: Accounts that Approved keep
    # Transactions pointing here until they Approve the removal.
    op.create_table(
        "shared_expenses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "group_id",
            sa.Integer(),
            sa.ForeignKey("groups.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column(
            "payer_member_id",
            sa.Integer(),
            sa.ForeignKey("group_members.id"),
            nullable=False,
        ),
        sa.Column(
            "entered_by_member_id",
            sa.Integer(),
            sa.ForeignKey("group_members.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "changed_by_member_id",
            sa.Integer(),
            sa.ForeignKey("group_members.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    for column in (
        "group_id",
        "payer_member_id",
        "entered_by_member_id",
        "changed_by_member_id",
    ):
        op.create_index(f"ix_shared_expenses_{column}", "shared_expenses", [column])
    # One Share per Member a Shared Expense was for, exact to the cent.
    op.create_table(
        "shared_expense_shares",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "shared_expense_id",
            sa.Integer(),
            sa.ForeignKey("shared_expenses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "member_id",
            sa.Integer(),
            sa.ForeignKey("group_members.id"),
            nullable=False,
        ),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
    )
    for column in ("shared_expense_id", "member_id"):
        op.create_index(
            f"ix_shared_expense_shares_{column}", "shared_expense_shares", [column]
        )
    op.create_index(
        "uq_shared_expense_shares_expense_member",
        "shared_expense_shares",
        ["shared_expense_id", "member_id"],
        unique=True,
    )
    # A Draft Transaction now has a second producer besides the Assistant
    # (ADR-0039): its origin, the Shared Expense behind it, the bundle it
    # is Approved with and what Approving does. Existing Drafts are the
    # Assistant's.
    op.add_column(
        "draft_transactions",
        sa.Column(
            "origin", sa.String(length=20), server_default="assistant", nullable=False
        ),
    )
    op.add_column(
        "draft_transactions",
        sa.Column("shared_expense_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "draft_transactions",
        sa.Column("bundle_key", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "draft_transactions", sa.Column("purpose", sa.String(length=20), nullable=True)
    )
    op.create_foreign_key(
        op.f("fk_draft_transactions_shared_expense_id"),
        "draft_transactions",
        "shared_expenses",
        ["shared_expense_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        op.f("ix_draft_transactions_shared_expense_id"),
        "draft_transactions",
        ["shared_expense_id"],
    )
    # A Transaction remembers the Shared Expense it came from, so a
    # correction can replace exactly the right rows. SET NULL: a Group that
    # disappears leaves ordinary Transactions behind.
    op.add_column(
        "transactions", sa.Column("shared_expense_id", sa.Integer(), nullable=True)
    )
    op.create_foreign_key(
        op.f("fk_transactions_shared_expense_id"),
        "transactions",
        "shared_expenses",
        ["shared_expense_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_transactions_shared_expense_id"),
        "transactions",
        ["shared_expense_id"],
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_transactions_shared_expense_id"), table_name="transactions")
    op.drop_constraint(
        op.f("fk_transactions_shared_expense_id"), "transactions", type_="foreignkey"
    )
    op.drop_column("transactions", "shared_expense_id")
    op.drop_index(
        op.f("ix_draft_transactions_shared_expense_id"),
        table_name="draft_transactions",
    )
    op.drop_constraint(
        op.f("fk_draft_transactions_shared_expense_id"),
        "draft_transactions",
        type_="foreignkey",
    )
    op.drop_column("draft_transactions", "purpose")
    op.drop_column("draft_transactions", "bundle_key")
    op.drop_column("draft_transactions", "shared_expense_id")
    op.drop_column("draft_transactions", "origin")
    op.drop_table("shared_expense_shares")
    op.drop_table("shared_expenses")
