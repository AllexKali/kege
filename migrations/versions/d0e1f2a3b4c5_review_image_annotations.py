"""Комментарии к областям на изображениях-вложениях ответа.

Revision ID: d0e1f2a3b4c5
Revises: c9d0e1f2a3b4

Добавляет в ``review_annotations`` привязку к вложению ответа
(``attachment_id``) и нормализованные координаты рамки (``image_x``,
``image_y``, ``image_width``, ``image_height``) для комментариев
к фрагментам изображений.
"""
from alembic import op
import sqlalchemy as sa
import sqlalchemy.dialects.postgresql as pg


revision = "d0e1f2a3b4c5"
down_revision = "c9d0e1f2a3b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "review_annotations",
        sa.Column("attachment_id", pg.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "review_annotations",
        sa.Column("image_x", sa.Float(), nullable=True),
    )
    op.add_column(
        "review_annotations",
        sa.Column("image_y", sa.Float(), nullable=True),
    )
    op.add_column(
        "review_annotations",
        sa.Column("image_width", sa.Float(), nullable=True),
    )
    op.add_column(
        "review_annotations",
        sa.Column("image_height", sa.Float(), nullable=True),
    )
    op.create_foreign_key(
        "fk_review_annotations_attachment_id",
        "review_annotations",
        "answer_attachments",
        ["attachment_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_review_annotations_attachment_id",
        "review_annotations",
        ["attachment_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_review_annotations_attachment_id", table_name="review_annotations")
    op.drop_constraint("fk_review_annotations_attachment_id", "review_annotations", type_="foreignkey")
    op.drop_column("review_annotations", "image_height")
    op.drop_column("review_annotations", "image_width")
    op.drop_column("review_annotations", "image_y")
    op.drop_column("review_annotations", "image_x")
    op.drop_column("review_annotations", "attachment_id")