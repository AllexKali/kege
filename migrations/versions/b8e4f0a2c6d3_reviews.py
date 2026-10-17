"""Проверка Части 2: журнал замечаний и баллы по критериям (ТЗ, разделы 10, 13).

Этап 4. Добавляет таблицы ручной проверки развёрнутых ответов преподавателем:

* ``reviews`` — проверка ответа ``student_answers`` (``draft`` / ``done``),
  итог, комментарий, времена и счётчик повторных открытий;
* ``review_criterion_scores`` — баллы по критериям рубрики (со снимком
  кода/названия/максимума, чтобы пережить перезапись рубрики);
* ``review_annotations`` — журнал снятых баллов (критерий, элемент,
  ``points_delta``, причина, поле и позиции фрагмента, цитата).

Также добавляет назначениям флаги ``show_review`` (показ результатов проверки
ученику) и ``allow_resubmit_part2`` (разрешить менять ответы Части 2).

Всё обратно совместимо: существующие попытки проверок не имеют, а назначения
получают значения по умолчанию (``show_review = true``).

Revision ID: b8e4f0a2c6d3
Revises: a7b3c9d1e5f2
Create Date: 2026-10-17 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "b8e4f0a2c6d3"
down_revision: Union[str, None] = "a7b3c9d1e5f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "reviews",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("student_answer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reviewer_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="draft", nullable=False),
        sa.Column("total_score", sa.Float(), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("reopen_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_reopened_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(
            ["student_answer_id"], ["student_answers.id"],
            name="fk_reviews_student_answer_id", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_id"], ["users.id"], name="fk_reviews_reviewer_id", ondelete="SET NULL"
        ),
        sa.UniqueConstraint("student_answer_id", name="uq_reviews_student_answer_id"),
    )
    op.create_index("ix_reviews_student_answer_id", "reviews", ["student_answer_id"])

    op.create_table(
        "review_criterion_scores",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("review_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("criterion_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("criterion_code", sa.String(length=16), nullable=True),
        sa.Column("criterion_title", sa.String(length=255), nullable=True),
        sa.Column("max_points", sa.Float(), server_default="0", nullable=False),
        sa.Column("points", sa.Float(), server_default="0", nullable=False),
        sa.Column("checked_elements", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.ForeignKeyConstraint(
            ["review_id"], ["reviews.id"],
            name="fk_review_criterion_scores_review_id", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["criterion_id"], ["rubric_criteria.id"],
            name="fk_review_criterion_scores_criterion_id", ondelete="SET NULL",
        ),
    )
    op.create_index("ix_review_criterion_scores_review_id", "review_criterion_scores", ["review_id"])

    op.create_table(
        "review_annotations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("review_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("criterion_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("criterion_title", sa.String(length=255), nullable=True),
        sa.Column("element_index", sa.Integer(), nullable=True),
        sa.Column("element_label", sa.String(length=500), nullable=True),
        sa.Column("points_delta", sa.Float(), server_default="0", nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("field", sa.String(length=255), nullable=True),
        sa.Column("start", sa.Integer(), nullable=True),
        sa.Column("end", sa.Integer(), nullable=True),
        sa.Column("quote", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["review_id"], ["reviews.id"],
            name="fk_review_annotations_review_id", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["criterion_id"], ["rubric_criteria.id"],
            name="fk_review_annotations_criterion_id", ondelete="SET NULL",
        ),
    )
    op.create_index("ix_review_annotations_review_id", "review_annotations", ["review_id"])

    op.add_column(
        "assignments",
        sa.Column("show_review", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )
    op.add_column(
        "assignments",
        sa.Column("allow_resubmit_part2", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("assignments", "allow_resubmit_part2")
    op.drop_column("assignments", "show_review")

    op.drop_index("ix_review_annotations_review_id", table_name="review_annotations")
    op.drop_table("review_annotations")
    op.drop_index("ix_review_criterion_scores_review_id", table_name="review_criterion_scores")
    op.drop_table("review_criterion_scores")
    op.drop_index("ix_reviews_student_answer_id", table_name="reviews")
    op.drop_table("reviews")
