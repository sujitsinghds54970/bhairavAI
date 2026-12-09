"""Merge the creator-scope and tenant-memory migration heads.

Revision ID: f391d07a4b16
Revises: e4a1f0579b21, b25d8b7cc1f4
Create Date: 2026-11-02 00:00:00.000000
"""

from collections.abc import Sequence

revision: str = "f391d07a4b16"
down_revision: tuple[str, str] = ("e4a1f0579b21", "b25d8b7cc1f4")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
