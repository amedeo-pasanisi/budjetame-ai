"""draft_shared_expenses, draft_shared_expense_shares: what the Assistant writes for a Group (issue #149)

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-03

"""

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # A Draft Shared Expense is its author's own data (ADR-0036, ADR-0039):
    # it goes with the Account, and every reference is ON DELETE SET NULL —
    # a Group, Member, Wallet or Category that is gone leaves the Draft in
    # place with that field missing, like a Draft Transaction.
    op.create_table(
        "draft_shared_expenses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "account_id",
            sa.Integer(),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "group_id",
            sa.Integer(),
            sa.ForeignKey("groups.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("date", sa.Date(), nullable=True),
        sa.Column("amount", sa.Numeric(12, 2), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "payer_member_id",
            sa.Integer(),
            sa.ForeignKey("group_members.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "wallet_id",
            sa.Integer(),
            sa.ForeignKey("wallets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "category_id",
            sa.Integer(),
            sa.ForeignKey("categories.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    for column in (
        "account_id",
        "group_id",
        "payer_member_id",
        "wallet_id",
        "category_id",
    ):
        op.create_index(
            f"ix_draft_shared_expenses_{column}", "draft_shared_expenses", [column]
        )
    # The Members it was for. No row is the default — everyone, equally; an
    # amount on the rows makes them typed Shares.
    op.create_table(
        "draft_shared_expense_shares",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "draft_shared_expense_id",
            sa.Integer(),
            sa.ForeignKey("draft_shared_expenses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "member_id",
            sa.Integer(),
            sa.ForeignKey("group_members.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("amount", sa.Numeric(12, 2), nullable=True),
    )
    for column in ("draft_shared_expense_id", "member_id"):
        op.create_index(
            f"ix_draft_shared_expense_shares_{column}",
            "draft_shared_expense_shares",
            [column],
        )
    op.create_index(
        "uq_draft_shared_expense_shares_draft_member",
        "draft_shared_expense_shares",
        ["draft_shared_expense_id", "member_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_table("draft_shared_expense_shares")
    op.drop_table("draft_shared_expenses")
