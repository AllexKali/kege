"""Merge assignment timestamp and subject profile migration branches

Revision ID: d9e3a7c1f5b2
Revises: a8c2d4e6f810, e7b9c1d3f5a6
Create Date: 2026-10-27 00:00:00.000000

"""
from typing import Sequence, Union


revision: str = "d9e3a7c1f5b2"
down_revision: Union[str, tuple[str, str], None] = (
    "a8c2d4e6f810",
    "e7b9c1d3f5a6",
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
