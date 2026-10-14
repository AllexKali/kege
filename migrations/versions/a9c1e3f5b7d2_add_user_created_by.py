"""Add users.created_by_id (teacher owns the students it created)

Учитель без самостоятельной регистрации создаёт учеников и должен видеть /
управлять только ими. Добавляем ссылку «кто создал пользователя».

Для уже существующих строк делаем бэкфилл: ученику проставляем того учителя,
в группе которого он состоит (если состоит в нескольких — берём самую раннюю
по joined_at). Так исторические ученики не «потеряются» для своих учителей.

Revision ID: a9c1e3f5b7d2
Revises: f7c1a2b3d4e5
Create Date: 2026-10-14 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a9c1e3f5b7d2"
down_revision: Union[str, None] = "f7c1a2b3d4e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("created_by_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "fk_users_created_by_id_users",
        "users",
        "users",
        ["created_by_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_users_created_by_id", "users", ["created_by_id"], unique=False)

    # Бэкфилл: привязываем существующих учеников к учителю их (самой ранней) группы.
    op.execute(
        """
        UPDATE users u
        SET created_by_id = sub.teacher_id
        FROM (
            SELECT DISTINCT ON (gs.student_id) gs.student_id, g.teacher_id
            FROM group_students gs
            JOIN groups g ON g.id = gs.group_id
            ORDER BY gs.student_id, gs.joined_at
        ) sub
        WHERE u.id = sub.student_id AND u.created_by_id IS NULL
        """
    )


def downgrade() -> None:
    op.drop_index("ix_users_created_by_id", table_name="users")
    op.drop_constraint("fk_users_created_by_id_users", "users", type_="foreignkey")
    op.drop_column("users", "created_by_id")
