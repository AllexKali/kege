"""Рубрики заданий Части 2 (ТЗ, разделы 9.2, 13)

Этап 3 мульсубъектной платформы: у каждого задания ``extended`` появляется
рубрика — набор критериев для ручной проверки преподавателем.

* ``rubrics`` — рубрика задания: эталонный ответ, указания по оцениванию,
  типовые причины снятия баллов; одно задание — одна рубрика;
* ``rubric_criteria`` — критерии рубрики: режим ``checklist`` (элементы
  эталона + шкала «число верных элементов → баллы») или ``deduction``
  (снятие баллов с максимума за замечания).

Обе таблицы обратно совместимы: существующие задания рубрик не имеют.

Revision ID: a7b3c9d1e5f2
Revises: d1f0e9a8b7c6
Create Date: 2026-10-17 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "a7b3c9d1e5f2"
down_revision: Union[str, None] = "d1f0e9a8b7c6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "rubrics",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("task_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("subject", sa.String(length=50), server_default="informatics", nullable=False),
        sa.Column("author_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reference_answer", sa.Text(), nullable=True),
        sa.Column("guidance", sa.Text(), nullable=True),
        sa.Column("typical_reasons", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], name="fk_rubrics_task_id", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["subject"], ["subjects.code"], name="fk_rubrics_subject", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], name="fk_rubrics_author_id", ondelete="SET NULL"),
        sa.UniqueConstraint("task_id", name="uq_rubrics_task_id"),
    )
    op.create_index("ix_rubrics_task_id", "rubrics", ["task_id"])
    op.create_index("ix_rubrics_subject", "rubrics", ["subject"])

    op.create_table(
        "rubric_criteria",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("rubric_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("order", sa.Integer(), server_default="1", nullable=False),
        sa.Column("code", sa.String(length=16), nullable=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("max_points", sa.Float(), server_default="1", nullable=False),
        sa.Column("mode", sa.String(length=16), server_default="checklist", nullable=False),
        sa.Column("elements", postgresql.JSONB(), nullable=True),
        sa.Column("scale", postgresql.JSONB(), nullable=True),
        sa.Column("cancel_on_wrong", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("penalty", postgresql.JSONB(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["rubric_id"], ["rubrics.id"], name="fk_rubric_criteria_rubric_id", ondelete="CASCADE"),
        sa.UniqueConstraint("rubric_id", "order", name="uq_rubric_criteria_rubric_order"),
    )
    op.create_index("ix_rubric_criteria_rubric_id", "rubric_criteria", ["rubric_id"])


def downgrade() -> None:
    op.drop_index("ix_rubric_criteria_rubric_id", table_name="rubric_criteria")
    op.drop_table("rubric_criteria")
    op.drop_index("ix_rubrics_subject", table_name="rubrics")
    op.drop_index("ix_rubrics_task_id", table_name="rubrics")
    op.drop_table("rubrics")
