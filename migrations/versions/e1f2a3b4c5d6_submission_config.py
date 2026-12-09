"""Дополнительные каналы сдачи: файлы решения, код и комментарий.

Revision ID: e1f2a3b4c5d6
Revises: b4d5e6f7a8b9
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "e1f2a3b4c5d6"
down_revision: Union[str, None] = "b4d5e6f7a8b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Конфиг дополнительных каналов задания (JSONB, NULL — как раньше).
    op.add_column(
        "tasks",
        sa.Column("submission_config", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )

    # Артефакты ответа ученика.
    op.add_column("student_answers", sa.Column("comment", sa.Text(), nullable=True))
    op.add_column("student_answers", sa.Column("code", sa.Text(), nullable=True))
    op.add_column(
        "student_answers", sa.Column("code_language", sa.String(length=32), nullable=True)
    )

    # Файлы сдачи привязываются к ответу; размер — BigInteger на вырост.
    op.add_column(
        "media_assets",
        sa.Column("answer_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "media_assets",
        sa.Column("scope", sa.String(length=16), server_default="content", nullable=False),
    )
    op.add_column("media_assets", sa.Column("checksum", sa.String(length=64), nullable=True))
    op.add_column(
        "media_assets",
        sa.Column("storage_backend", sa.String(length=16), server_default="local", nullable=False),
    )
    op.alter_column(
        "media_assets",
        "size",
        existing_type=sa.Integer(),
        type_=sa.BigInteger(),
        existing_nullable=False,
    )
    op.create_foreign_key(
        "fk_media_assets_answer_id",
        "media_assets",
        "student_answers",
        ["answer_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_media_assets_answer_id", "media_assets", ["answer_id"], unique=False)
    op.create_index("ix_media_assets_scope", "media_assets", ["scope"], unique=False)

    op.create_table(
        "answer_attachments",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("answer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("media_asset_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(length=16), server_default="other", nullable=False),
        sa.Column("caption", sa.String(length=255), nullable=True),
        sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["answer_id"], ["student_answers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["media_asset_id"], ["media_assets.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "answer_id", "media_asset_id", name="uq_answer_attachments_answer_media"
        ),
    )
    op.create_index(
        "ix_answer_attachments_answer_id", "answer_attachments", ["answer_id"], unique=False
    )

    # Снимок конфига сдачи на момент старта попытки.
    op.create_table(
        "attempt_task_configs",
        sa.Column("attempt_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "submission_config", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["attempt_id"], ["test_attempts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("attempt_id", "task_id"),
    )


def downgrade() -> None:
    op.drop_table("attempt_task_configs")
    op.drop_index("ix_answer_attachments_answer_id", table_name="answer_attachments")
    op.drop_table("answer_attachments")
    op.drop_index("ix_media_assets_scope", table_name="media_assets")
    op.drop_index("ix_media_assets_answer_id", table_name="media_assets")
    op.drop_constraint("fk_media_assets_answer_id", "media_assets", type_="foreignkey")
    op.alter_column(
        "media_assets",
        "size",
        existing_type=sa.BigInteger(),
        type_=sa.Integer(),
        existing_nullable=False,
    )
    op.drop_column("media_assets", "storage_backend")
    op.drop_column("media_assets", "checksum")
    op.drop_column("media_assets", "scope")
    op.drop_column("media_assets", "answer_id")
    op.drop_column("student_answers", "code_language")
    op.drop_column("student_answers", "code")
    op.drop_column("student_answers", "comment")
    op.drop_column("tasks", "submission_config")
