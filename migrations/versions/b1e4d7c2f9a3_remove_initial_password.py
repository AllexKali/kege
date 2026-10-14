"""Replace users.initial_password with must_change_password

Пароли больше не хранятся в открытом виде. Вместо колонки `initial_password`
добавляем флаг `must_change_password`: он означает, что пароль выдал учитель и
ученик ещё не сменил его сам. Флаг сбрасывается при самостоятельной смене пароля.

Существующим пользователям, у которых был сохранён изначальный пароль, флаг
ставится в true (они его ещё не меняли).

Revision ID: b1e4d7c2f9a3
Revises: a9c1e3f5b7d2
Create Date: 2026-10-14 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b1e4d7c2f9a3"
down_revision: Union[str, None] = "a9c1e3f5b7d2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("must_change_password", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    # У кого сохранён изначальный пароль — тот его ещё не менял сам.
    op.execute("UPDATE users SET must_change_password = true WHERE initial_password IS NOT NULL")
    op.drop_column("users", "initial_password")


def downgrade() -> None:
    op.add_column("users", sa.Column("initial_password", sa.String(length=100), nullable=True))
    op.drop_column("users", "must_change_password")
