"""Тесты целостности миграций Alembic.

Ловят самую частую проблему миграций — расхождение истории (несколько ``head``
или ветка), из-за которого ``alembic upgrade head`` отрабатывает непредсказуемо,
а схема продакшена и тестов расходятся. Проверки не требуют БД и выполняются
мгновенно: они читают те же скрипты, что и сам alembic.
"""
import re
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
import pytest

from app.models.models import StudentReport

REPO_ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS_DIR = REPO_ROOT / "migrations" / "versions"
PUBLIC_TOKEN_REVISION = "d0a1b2c3d4e5"
PUBLIC_TOKEN_PARENT = "b1c2d3e4f5a7"
DROP_PUBLIC_TOKEN_REVISION = "e2b3c4d5e6f7"


@pytest.fixture(autouse=True)
def reset_db():
    """Миграционные проверки читают файлы и не требуют пересоздания БД."""
    yield


def _script_directory() -> ScriptDirectory:
    """Каталог миграций так, как его видит alembic (без подключения к БД)."""
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    return ScriptDirectory.from_config(cfg)


def _declared_revision_ids() -> dict[str, list[str]]:
    """Все объявленные в файлах revision ID (включая дубликаты)."""
    ids: dict[str, list[str]] = {}
    pattern = re.compile(r"^revision\s*(?::[^=]+)?=\s*[\"']([^\"']+)[\"']", re.MULTILINE)
    for path in sorted(MIGRATIONS_DIR.glob("*.py")):
        match = pattern.search(path.read_text(encoding="utf-8"))
        if match:
            ids.setdefault(match.group(1), []).append(path.name)
    return ids


def test_migration_revision_ids_are_unique():
    """Один revision ID не может быть объявлен в двух файлах (иначе цикл alembic)."""
    ids = _declared_revision_ids()
    duplicates = {rev: files for rev, files in ids.items() if len(files) > 1}
    assert not duplicates, f"дублирующиеся revision ID миграций: {duplicates}"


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


def test_public_token_migrations_are_in_chain_and_model_is_hash_only():
    """d0 исторически добавляла public_token, следующая ревизия удаляет колонку."""
    revisions = {rev.revision: rev for rev in _script_directory().walk_revisions()}
    assert PUBLIC_TOKEN_REVISION in revisions
    assert revisions[PUBLIC_TOKEN_REVISION].down_revision == PUBLIC_TOKEN_PARENT
    assert DROP_PUBLIC_TOKEN_REVISION in revisions
    assert revisions[DROP_PUBLIC_TOKEN_REVISION].down_revision == PUBLIC_TOKEN_REVISION

    assert "public_token" not in StudentReport.__table__.c
    assert "token_hash" in StudentReport.__table__.c

    add_source = (
        MIGRATIONS_DIR / f"{PUBLIC_TOKEN_REVISION}_student_report_public_token.py"
    ).read_text(encoding="utf-8")
    assert "public_token" in add_source
    assert "add_column" in add_source and "drop_column" in add_source
    assert "get_columns" in add_source

    drop_source = (
        MIGRATIONS_DIR / f"{DROP_PUBLIC_TOKEN_REVISION}_drop_student_report_public_token.py"
    ).read_text(encoding="utf-8")
    assert "public_token" in drop_source
    assert "drop_column" in drop_source
    assert "get_columns" in drop_source
