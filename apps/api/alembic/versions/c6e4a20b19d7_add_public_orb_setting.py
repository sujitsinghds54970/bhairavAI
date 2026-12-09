"""Add public orb visibility setting.

Revision ID: c6e4a20b19d7
Revises: a945e0db41c2
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c6e4a20b19d7"
down_revision: str | None = "a945e0db41c2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "brand_settings",
        sa.Column("show_public_orb", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("brand_settings", "show_public_orb")
