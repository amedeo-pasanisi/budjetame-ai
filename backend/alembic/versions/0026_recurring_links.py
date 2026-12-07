"""recurring links: the links leave the Transaction row for their own relation (issue #164, ADR-0041)

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-07

"""

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # A Transaction is about to pay many Occurrences (ADR-0041), so a
    # Recurring link stops being three columns of the Transaction and
    # becomes a row of its own: the Transaction, exactly one of a Recurring
    # Cost or a Recurring Income, and the pinned Occurrence date. This
    # migration only moves what is there — still one link per Transaction.
    #
    # The link goes with its Transaction and with its definition (both ON
    # DELETE CASCADE): a definition that goes takes its links and leaves
    # the Transaction an ordinary one, as ON DELETE SET NULL did on the
    # old columns.
    op.create_table(
        "recurring_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "transaction_id",
            sa.Integer(),
            sa.ForeignKey("transactions.id", ondelete="CASCADE"),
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
        # Nullable only because the old columns allowed a link with no pin
        # (an Undo or a Restore that named a definition and no date); such
        # a link is copied as it is, so no Expense turns Discretionary.
        sa.Column("occurrence_date", sa.Date(), nullable=True),
        sa.CheckConstraint(
            "num_nonnulls(recurring_cost_id, recurring_income_id) = 1",
            name="ck_recurring_links_one_definition",
        ),
    )
    op.create_index(
        "ix_recurring_links_transaction_id", "recurring_links", ["transaction_id"]
    )
    # An Occurrence is paid by at most one link (ADR-0010, ADR-0041), per
    # kind: the guard the two partial unique indexes on transactions were,
    # holding even under a concurrent double-link race. They also serve the
    # lookups by definition.
    op.create_index(
        "uq_recurring_links_cost_occurrence",
        "recurring_links",
        ["recurring_cost_id", "occurrence_date"],
        unique=True,
        postgresql_where=sa.text("recurring_cost_id IS NOT NULL"),
    )
    op.create_index(
        "uq_recurring_links_income_occurrence",
        "recurring_links",
        ["recurring_income_id", "occurrence_date"],
        unique=True,
        postgresql_where=sa.text("recurring_income_id IS NOT NULL"),
    )
    # Every existing link, with its pin. In Transaction order, so link ids
    # follow the ledger. A row carrying both columns (no rule ever allowed
    # it) would become one link per kind, both on the shared pin.
    op.execute(
        """
        INSERT INTO recurring_links (transaction_id, recurring_cost_id, occurrence_date)
        SELECT id, recurring_cost_id, occurrence_date
        FROM transactions
        WHERE recurring_cost_id IS NOT NULL
        ORDER BY id
        """
    )
    op.execute(
        """
        INSERT INTO recurring_links (transaction_id, recurring_income_id, occurrence_date)
        SELECT id, recurring_income_id, occurrence_date
        FROM transactions
        WHERE recurring_income_id IS NOT NULL
        ORDER BY id
        """
    )
    # Dropping a column drops its indexes and its foreign key with it:
    # ix_/fk_transactions_recurring_{cost,income}_id and the two
    # uq_transactions_{cost,income}_occurrence.
    op.drop_column("transactions", "recurring_cost_id")
    op.drop_column("transactions", "recurring_income_id")
    op.drop_column("transactions", "occurrence_date")


def downgrade() -> None:
    # The three columns come back as migrations 0010 and 0012 made them.
    #
    # LOSSY: the columns hold one link per Transaction. Once a Transaction
    # carries several (ADR-0041, from issue #165 on) only its first link —
    # the lowest link id — survives the downgrade; the Occurrences its
    # other links paid become Unpaid again.
    op.add_column(
        "transactions", sa.Column("recurring_cost_id", sa.Integer(), nullable=True)
    )
    op.add_column(
        "transactions", sa.Column("occurrence_date", sa.Date(), nullable=True)
    )
    op.add_column(
        "transactions", sa.Column("recurring_income_id", sa.Integer(), nullable=True)
    )
    op.execute(
        """
        UPDATE transactions AS t
        SET recurring_cost_id = l.recurring_cost_id,
            recurring_income_id = l.recurring_income_id,
            occurrence_date = l.occurrence_date
        FROM (
            SELECT DISTINCT ON (transaction_id)
                transaction_id, recurring_cost_id, recurring_income_id, occurrence_date
            FROM recurring_links
            ORDER BY transaction_id, id
        ) AS l
        WHERE l.transaction_id = t.id
        """
    )
    op.create_foreign_key(
        op.f("fk_transactions_recurring_cost_id"),
        "transactions",
        "recurring_costs",
        ["recurring_cost_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_transactions_recurring_cost_id"),
        "transactions",
        ["recurring_cost_id"],
    )
    op.create_index(
        "uq_transactions_cost_occurrence",
        "transactions",
        ["recurring_cost_id", "occurrence_date"],
        unique=True,
        postgresql_where=sa.text(
            "recurring_cost_id IS NOT NULL AND occurrence_date IS NOT NULL"
        ),
    )
    op.create_foreign_key(
        op.f("fk_transactions_recurring_income_id"),
        "transactions",
        "recurring_incomes",
        ["recurring_income_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_transactions_recurring_income_id"),
        "transactions",
        ["recurring_income_id"],
    )
    op.create_index(
        "uq_transactions_income_occurrence",
        "transactions",
        ["recurring_income_id", "occurrence_date"],
        unique=True,
        postgresql_where=sa.text(
            "recurring_income_id IS NOT NULL AND occurrence_date IS NOT NULL"
        ),
    )
    op.drop_table("recurring_links")
