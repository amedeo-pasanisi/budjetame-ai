"""accounts: whether the email was ever proven, and the epoch of its sessions (ADR-0021, amended)

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-19

"""

import sqlalchemy as sa
from alembic import op

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # Registration takes an email on trust (ADR-0020): `email_proven` says
    # whether its owner ever showed up — through Google, or through the
    # link of a password-reset email. An Account that has no password was
    # made by Google and is proven; every other existing one starts
    # unproven, since nothing on record says otherwise. The first Google
    # sign-in of such an Account drops its password (its owner sets a new
    # one with a reset email).
    op.add_column(
        "accounts",
        sa.Column(
            "email_proven", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.execute("UPDATE accounts SET email_proven = true WHERE password_hash IS NULL")
    # A session token carries the epoch it was issued in and is refused
    # once the Account has moved on: raising the epoch signs every open
    # session out. A token from before this column carries none and reads
    # as epoch 0, the value every existing Account starts at, so nobody is
    # signed out by the migration.
    op.add_column(
        "accounts",
        sa.Column("session_epoch", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("accounts", "session_epoch")
    op.drop_column("accounts", "email_proven")
