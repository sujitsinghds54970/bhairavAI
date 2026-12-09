"""Add PII masking setting to tenant model configuration.

Revision ID: 0d2e7a6c4f91
Revises: f7d2a1b8c901
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0d2e7a6c4f91"
down_revision: str | None = "f7d2a1b8c901"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "model_configs",
        sa.Column(
            "enable_pii_masking",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("model_configs", "enable_pii_masking")
