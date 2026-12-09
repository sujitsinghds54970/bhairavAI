"""Add cloud/local model source setting.

Revision ID: f7d2a1b8c901
Revises: 8d21a6c5f3b4
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f7d2a1b8c901"
down_revision: str | None = "8d21a6c5f3b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "model_configs",
        sa.Column(
            "model_source",
            sa.String(length=16),
            server_default="CLOUD",
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("model_configs", "model_source")
