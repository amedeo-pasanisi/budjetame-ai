"""contact links: an invitation from a Contact Wallet, and the tie between two (ADR-0040)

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
    # The pending invitation of a Contact Wallet (issue #155): one per
    # Wallet, deleted when opened or revoked — single-use by construction.
    op.create_table(
        "contact_invitations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "account_id",
            sa.Integer(),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "wallet_id",
            sa.Integer(),
            sa.ForeignKey("wallets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("inviter_name", sa.String(length=80), nullable=False),
        sa.Column("token", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint("wallet_id", name="uq_contact_invitations_wallet_id"),
        sa.UniqueConstraint("token", name="uq_contact_invitations_token"),
    )
    op.create_index(
        "ix_contact_invitations_account_id", "contact_invitations", ["account_id"]
    )

    # The Contact link: the one table two Accounts share. Every foreign key
    # cascades, so deleting a Wallet or an Account — and a Restore, which
    # replaces every Wallet — removes the link with it: none can dangle.
    op.create_table(
        "contact_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "inviter_account_id",
            sa.Integer(),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "inviter_wallet_id",
            sa.Integer(),
            sa.ForeignKey("wallets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "invitee_account_id",
            sa.Integer(),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "invitee_wallet_id",
            sa.Integer(),
            sa.ForeignKey("wallets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("inviter_name", sa.String(length=80), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        # A Contact Wallet carries at most one Contact link.
        sa.UniqueConstraint(
            "inviter_wallet_id", name="uq_contact_links_inviter_wallet_id"
        ),
        sa.UniqueConstraint(
            "invitee_wallet_id", name="uq_contact_links_invitee_wallet_id"
        ),
        sa.CheckConstraint(
            "inviter_account_id <> invitee_account_id",
            name="ck_contact_links_two_accounts",
        ),
    )
    op.create_index(
        "ix_contact_links_inviter_account_id", "contact_links", ["inviter_account_id"]
    )
    op.create_index(
        "ix_contact_links_invitee_account_id", "contact_links", ["invitee_account_id"]
    )
    # Two Accounts have at most one link between them, whoever invited.
    op.create_index(
        "uq_contact_links_account_pair",
        "contact_links",
        [
            sa.text("least(inviter_account_id, invitee_account_id)"),
            sa.text("greatest(inviter_account_id, invitee_account_id)"),
        ],
        unique=True,
    )


def downgrade() -> None:
    op.drop_table("contact_links")
    op.drop_table("contact_invitations")
