"""Тесты целостности миграций Alembic.

Ловят самую частую проблему миграций — расхождение истории (несколько ``head``
или ветка), из-за которого ``alembic upgrade head`` отрабатывает непредсказуемо,
а схема продакшена и тестов расходятся. Проверки не требуют БД и выполняются
мгновенно: они читают те же скрипты, что и сам alembic.
"""
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def reset_db():
    """Миграционные проверки читают файлы и не требуют пересоздания БД."""
    yield


def _script_directory() -> ScriptDirectory:
    """Каталог миграций так, как его видит alembic (без подключения к БД)."""
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return ScriptDirectory.from_config(cfg)


def test_single_migration_head():
    """Ровно один head: иначе ``upgrade head`` неоднозначен."""
    heads = _script_directory().get_heads()
    assert len(heads) == 1, f"в миграциях несколько head-ревизий: {heads}"


def test_migrations_form_single_linear_chain():
    """История линейна: нет merge-точек и веток."""
    revisions = list(_script_directory().walk_revisions())
    all_ids = {rev.revision for rev in revisions}
    assert revisions, "не найдено ни одной миграции"

    down_refs: list[str] = []
    for rev in revisions:
        down = rev.down_revision
        assert not isinstance(down, tuple), (
            f"миграция {rev.revision} имеет несколько предков (merge-точка)"
        )
        if down is not None:
            assert down in all_ids, f"миграция {rev.revision} ссылается на неизвестного предка {down}"
            down_refs.append(down)

    assert len(down_refs) == len(set(down_refs)), "у одной миграции больше одного потомка (ветка)"
    assert len(revisions) - 1 == len(down_refs), "в истории миграций есть разрыв"
