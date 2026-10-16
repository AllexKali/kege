"""Stimuli and media assets for own content storage

Этап 2 мультисубъектной платформы (ТЗ, разделы 7, 9, 13):

* ``stimuli`` — общее условие для группы заданий (текст источника, схема,
  таблица, фрагменты); задание ссылается на стимул через ``tasks.stimulus_id``;
* ``media_assets`` — собственное хранилище медиа: метаданные и относительный
  путь к файлу в томе Docker (сам файл в БД не хранится); раздача через
  ``/api/v1/media/{id}`` с проверкой доступа к варианту.

Обе таблицы обратно совместимы: существующие задания получают ``stimulus_id``
= NULL.

Revision ID: c4e5f6a7b8d9
Revises: f2a3b4c5d6e7
Create Date: 2026-10-16 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "c4e5f6a7b8d9"
down_revision: Union[str, None] = "f2a3b4c5d6e7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "stimuli",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("subject", sa.String(length=50), server_default="informatics", nullable=False),
        sa.Column("kind", sa.String(length=16), server_default="text", nullable=False),
        sa.Column("title", sa.String(length=255), nullable=True),
        sa.Column("content", sa.Text(), server_default="", nullable=False),
        sa.Column("author_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("is_public", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["subject"], ["subjects.code"], name="fk_stimuli_subject", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], name="fk_stimuli_author_id", ondelete="SET NULL"),
    )
    op.create_index("ix_stimuli_subject", "stimuli", ["subject"])

    op.create_table(
        "media_assets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=100), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("storage_path", sa.String(length=500), nullable=False),
        sa.Column("subject", sa.String(length=50), nullable=True),
        sa.Column("author_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("variant_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["subject"], ["subjects.code"], name="fk_media_assets_subject", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], name="fk_media_assets_author_id", ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["variant_id"], ["test_templates.id"], name="fk_media_assets_variant_id", ondelete="SET NULL"),
    )
    op.create_index("ix_media_assets_variant_id", "media_assets", ["variant_id"])

    op.add_column(
        "tasks",
        sa.Column("stimulus_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_index("ix_tasks_stimulus_id", "tasks", ["stimulus_id"])
    op.create_foreign_key(
        "fk_tasks_stimulus_id", "tasks", "stimuli",
        ["stimulus_id"], ["id"], ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_tasks_stimulus_id", "tasks", type_="foreignkey")
    op.drop_index("ix_tasks_stimulus_id", table_name="tasks")
    op.drop_column("tasks", "stimulus_id")

    op.drop_index("ix_media_assets_variant_id", table_name="media_assets")
    op.drop_table("media_assets")
    op.drop_index("ix_stimuli_subject", table_name="stimuli")
    op.drop_table("stimuli")
