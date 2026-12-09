"""Add an owner-controlled public realtime voice toggle.

Revision ID: a6c41d9e2b73
Revises: 0d2e7a6c4f91
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a6c41d9e2b73"
down_revision: str | None = "0d2e7a6c4f91"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "brand_settings",
        sa.Column(
            "allow_public_voice",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("brand_settings", "allow_public_voice")
