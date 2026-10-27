"""Keep migration revision used by v0.3.11 on the linear history

Revision ID: d9e3a7c1f5b2
Revises: a8c2d4e6f810
Create Date: 2026-10-27 00:00:00.000000

This is an empty compatibility revision. Earlier deployments may already
record this revision as applied, so retain its ID while removing the merge
parent relationship that created a second Alembic head.
"""
from typing import Sequence, Union


revision: str = "d9e3a7c1f5b2"
down_revision: Union[str, None] = "a8c2d4e6f810"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
