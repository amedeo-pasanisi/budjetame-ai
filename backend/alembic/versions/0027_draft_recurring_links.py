"""draft recurring links: a Draft Transaction lists the definitions it is meant to pay (issue #167, ADR-0041)

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-07

"""

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # A Transaction pays many Occurrences (ADR-0041), so a Draft stops
    # holding one Recurring Cost and one Recurring Income in two columns
    # and lists the definitions it is meant to pay, in order: one row per
    # entry, exactly one of the two definitions, and no pinned Occurrence —
    # the pins are made at Approve time. Nothing is unique: the same
    # definition may be listed twice.
    #
    # A row goes with its Draft and with its definition (both ON DELETE
    # CASCADE): a definition that goes leaves the Draft in place without
    # that entry, as ON DELETE SET NULL did on the old columns.
    op.create_table(
        "draft_recurring_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "draft_transaction_id",
            sa.Integer(),
            sa.ForeignKey("draft_transactions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "recurring_cost_id",
            sa.Integer(),
            sa.ForeignKey("recurring_costs.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "recurring_income_id",
            sa.Integer(),
            sa.ForeignKey("recurring_incomes.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "num_nonnulls(recurring_cost_id, recurring_income_id) = 1",
            name="ck_draft_recurring_links_one_definition",
        ),
    )
    for column in ("draft_transaction_id", "recurring_cost_id", "recurring_income_id"):
        op.create_index(
            f"ix_draft_recurring_links_{column}", "draft_recurring_links", [column]
        )
    # Every existing Draft's definition becomes its one entry. A Draft
    # carrying both columns (the Assistant never wrote one, the API allowed
    # it) lists its Recurring Cost first, the order Approve judged them in.
    # One statement, so the row ids — the list's order — follow that order.
    op.execute(
        """
        INSERT INTO draft_recurring_links
            (draft_transaction_id, recurring_cost_id, recurring_income_id)
        SELECT draft_transaction_id, recurring_cost_id, recurring_income_id
        FROM (
            SELECT id AS draft_transaction_id, recurring_cost_id,
                   NULL::integer AS recurring_income_id, 0 AS kind_order
            FROM draft_transactions
            WHERE recurring_cost_id IS NOT NULL
            UNION ALL
            SELECT id, NULL::integer, recurring_income_id, 1
            FROM draft_transactions
            WHERE recurring_income_id IS NOT NULL
        ) AS entries
        ORDER BY draft_transaction_id, kind_order
        """
    )
    # Dropping a column drops its index and its foreign key with it.
    op.drop_column("draft_transactions", "recurring_cost_id")
    op.drop_column("draft_transactions", "recurring_income_id")


def downgrade() -> None:
    # The two columns come back as migration 0021 made them.
    #
    # LOSSY: the columns hold one Recurring Cost and one Recurring Income
    # per Draft. Of a Draft listing several definitions only the first of
    # each kind — the lowest row id — survives the downgrade, and the order
    # between the two kinds is lost.
    for column, table in (
        ("recurring_cost_id", "recurring_costs"),
        ("recurring_income_id", "recurring_incomes"),
    ):
        op.add_column(
            "draft_transactions",
            sa.Column(
                column,
                sa.Integer(),
                sa.ForeignKey(f"{table}.id", ondelete="SET NULL"),
                nullable=True,
            ),
        )
        op.execute(
            f"""
            UPDATE draft_transactions AS d
            SET {column} = l.{column}
            FROM (
                SELECT DISTINCT ON (draft_transaction_id)
                    draft_transaction_id, {column}
                FROM draft_recurring_links
                WHERE {column} IS NOT NULL
                ORDER BY draft_transaction_id, id
            ) AS l
            WHERE l.draft_transaction_id = d.id
            """
        )
        op.create_index(
            f"ix_draft_transactions_{column}", "draft_transactions", [column]
        )
    op.drop_table("draft_recurring_links")
