"""Add persistent Owner Voice Presence settings.

Revision ID: g7b2e1c4d901
Revises: f28a7c913d6e
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "g7b2e1c4d901"
down_revision: str | None = "f28a7c913d6e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "brand_settings",
        sa.Column(
            "voice_presence_enabled",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )
    op.add_column(
        "brand_settings",
        sa.Column(
            "voice_spoken_responses",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
    )
    op.add_column(
        "brand_settings",
        sa.Column(
            "voice_barge_in",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
    )
    op.add_column(
        "brand_settings",
        sa.Column(
            "voice_wake_sensitivity",
            sa.Float(),
            server_default=sa.text("0.5"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("brand_settings", "voice_wake_sensitivity")
    op.drop_column("brand_settings", "voice_barge_in")
    op.drop_column("brand_settings", "voice_spoken_responses")
    op.drop_column("brand_settings", "voice_presence_enabled")
