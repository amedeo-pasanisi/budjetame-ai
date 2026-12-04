"""transactions: a Transfer remembers the Shared Expense form wrote it (ADR-0040)

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-04

"""

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # A Shared Expense is not stored (ADR-0040): Save writes ordinary
    # Transactions. The one thing kept is this mark on the Transfers the
    # form wrote — a contact's Share — read only by mirroring (issue #157),
    # which proposes such a Transfer to the other Account as an Expense and
    # not as money received. Every existing row was typed by hand: false.
    op.add_column(
        "transactions",
        sa.Column(
            "is_share", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )


def downgrade() -> None:
    op.drop_column("transactions", "is_share")
