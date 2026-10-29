"""Merge free response task and deadline index migration heads.

Revision ID: c3d4e5f6a7b8
Revises: a8b9c0d1e2f3, b7d4e2f1a9c3
"""
from typing import Sequence, Union

revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, Sequence[str], None] = ("a8b9c0d1e2f3", "b7d4e2f1a9c3")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
