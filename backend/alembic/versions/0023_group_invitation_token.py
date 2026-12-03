"""groups: the invitation token behind a Group's one revocable link (ADR-0037)

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-03

"""

import secrets

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # One token per Group; revoking replaces it (issue #140). Groups created
    # before this revision get a fresh one each, then the column is closed.
    op.add_column(
        "groups", sa.Column("invitation_token", sa.String(length=64), nullable=True)
    )
    connection = op.get_bind()
    for (group_id,) in connection.execute(sa.text("SELECT id FROM groups")).all():
        connection.execute(
            sa.text("UPDATE groups SET invitation_token = :token WHERE id = :id"),
            {"token": secrets.token_urlsafe(24), "id": group_id},
        )
    op.alter_column("groups", "invitation_token", nullable=False)
    op.create_index(
        "uq_groups_invitation_token", "groups", ["invitation_token"], unique=True
    )


def downgrade() -> None:
    op.drop_index("uq_groups_invitation_token", table_name="groups")
    op.drop_column("groups", "invitation_token")
