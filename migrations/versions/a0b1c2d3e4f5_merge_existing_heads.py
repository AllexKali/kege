"""Merge the existing assignment and user ownership migration branches."""
from typing import Sequence, Union


revision: str = "a0b1c2d3e4f5"
down_revision: Union[str, Sequence[str], None] = (
    "a9c1e3f5b7d2",
    "b5c8d2e4f6a1",
)
branch_labels = None
depends_on = None
