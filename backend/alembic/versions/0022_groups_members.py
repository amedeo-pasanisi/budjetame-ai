"""groups, group_members, member_links: the shared Group data (ADR-0037/0038)

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-03

"""

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # A Group is owned by no Account (ADR-0037): no account_id column. It is
    # authorised by claim, through group_members.account_id.
    op.create_table(
        "groups",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    # A Member is a name first; the claiming Account is optional and a
    # deleted Account releases its claim (SET NULL), the name staying.
    op.create_table(
        "group_members",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "group_id",
            sa.Integer(),
            sa.ForeignKey("groups.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column(
            "account_id",
            sa.Integer(),
            sa.ForeignKey("accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_group_members_group_id", "group_members", ["group_id"])
    op.create_index("ix_group_members_account_id", "group_members", ["account_id"])
    op.create_index(
        "uq_group_members_group_name_lower",
        "group_members",
        ["group_id", sa.text("lower(name)")],
        unique=True,
    )
    op.create_index(
        "uq_group_members_group_position",
        "group_members",
        ["group_id", "position"],
        unique=True,
    )
    # One Account claims at most one Member per Group.
    op.create_index(
        "uq_group_members_group_account",
        "group_members",
        ["group_id", "account_id"],
        unique=True,
        postgresql_where=sa.text("account_id IS NOT NULL"),
    )
    # Per-Account: which Contact Wallet stands for a Member (ADR-0038).
    op.create_table(
        "member_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "account_id",
            sa.Integer(),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "member_id",
            sa.Integer(),
            sa.ForeignKey("group_members.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "wallet_id",
            sa.Integer(),
            sa.ForeignKey("wallets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    for column in ("account_id", "member_id", "wallet_id"):
        op.create_index(f"ix_member_links_{column}", "member_links", [column])
    op.create_index(
        "uq_member_links_account_member",
        "member_links",
        ["account_id", "member_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_table("member_links")
    op.drop_table("group_members")
    op.drop_table("groups")
