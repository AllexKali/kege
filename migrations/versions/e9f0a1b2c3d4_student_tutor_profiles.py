"""Add tutor-cabinet student sources and profiles."""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "e9f0a1b2c3d4"
down_revision: Union[str, None] = "d8e9f0a1b2c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "student_sources",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_by_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("created_by_id", "name", name="uq_student_sources_owner_name"),
    )
    op.create_index("ix_student_sources_created_by_id", "student_sources", ["created_by_id"])

    op.create_table(
        "student_profiles",
        sa.Column("student_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=True),
        sa.Column("source_note", sa.String(length=255), nullable=True),
        sa.Column("category", sa.String(length=16), server_default="regular", nullable=False),
        sa.Column("private_basis", sa.String(length=500), nullable=True),
        sa.Column("payment_type", sa.String(length=16), nullable=True),
        sa.Column("payment_note", sa.String(length=500), nullable=True),
        sa.Column("private_group_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["student_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_id"], ["student_sources.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["private_group_id"], ["groups.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("student_id"),
    )
    op.create_index("ix_student_profiles_source_id", "student_profiles", ["source_id"])
    op.create_index("ix_student_profiles_private_group_id", "student_profiles", ["private_group_id"])


def downgrade() -> None:
    op.drop_index("ix_student_profiles_private_group_id", table_name="student_profiles")
    op.drop_index("ix_student_profiles_source_id", table_name="student_profiles")
    op.drop_table("student_profiles")
    op.drop_index("ix_student_sources_created_by_id", table_name="student_sources")
    op.drop_table("student_sources")
