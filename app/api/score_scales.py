"""Шкала перевода первичного балла в тестовый (ТЗ, разделы 4.2, 13, 18.5).

Для предмета и года хранится таблица «первичный балл → тестовый балл». Учитель
настраивает шкалы только по своим предметам, администратор — по любым. Шкала
используется аналитикой, чтобы показать итог попытки в тестовых баллах
(например, 100-балльная шкала информатики, ТЗ §19.5).

Доступ: ``GET`` и ``PUT`` требуют роль teacher (администратор проходит по
любому предмету). Несовпадение предмета даёт 403 (нет доступа) либо 404/422
(неизвестный предмет/год).
"""
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.access import has_subject, is_admin, teacher_subject_codes
from app.api.deps import require_role
from app.core.business_log import log_event
from app.core.database import get_db
from app.models.models import ScoreScale, ScoreScaleSetting, Subject, User
from app.schemas.score_scale import ScoreScaleConvertOut, ScoreScaleIn, ScoreScaleOut
from app.subjects import get_profile

router = APIRouter(prefix="/api/v1/score-scales", tags=["Score scales"])


def _profile_max_primary_for(subject: str) -> Optional[int]:
    """Максимум первичного балла по профилю предмета.

    Профиль сам сводит максимумы частей и заданий: у истории и обществознания
    максимумы известны не для всех номеров, а итог задан по частям. Это значение
    используется по умолчанию, пока для шкалы не задан свой максимум.
    """
    profile = get_profile(subject)
    if profile is None:
        return None
    total = profile.max_primary_score
    return int(total) if total else None


def _to_out(
    subject: str, year: int, rows: List[ScoreScale], max_primary: Optional[int]
) -> ScoreScaleOut:
    return ScoreScaleOut(
        subject=subject,
        year=year,
        max_primary_score=max_primary,
        rows=[
            {"primary_score": row.primary_score, "test_score": row.test_score}
            for row in sorted(rows, key=lambda item: item.primary_score)
        ],
    )


async def convert_primary_score(
    session: AsyncSession, subject: str, year: Optional[int], primary_score: int
) -> Optional[int]:
    """Переводит первичный балл в тестовый по сохранённой шкале.

    Возвращает ``None``, если шкала для (предмет, год) не задана. Берётся строка
    с наибольшим ``primary_score <= primary_score`` (шкала ступенчатая).

    Если у варианта не указан год, используется единственная настроенная шкала
    предмета. При нескольких годах выбор неоднозначен — возвращается ``None``.
    """
    if year is None:
        years = (
            await session.execute(
                select(ScoreScale.year)
                .where(ScoreScale.subject == subject)
                .distinct()
            )
        ).scalars().all()
        if len(years) != 1:
            return None
        year = years[0]

    row = (
        await session.execute(
            select(ScoreScale)
            .where(
                ScoreScale.subject == subject,
                ScoreScale.year == year,
                ScoreScale.primary_score <= primary_score,
            )
            .order_by(ScoreScale.primary_score.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return row.test_score if row is not None else None


@router.get("", response_model=List[ScoreScaleOut])
@router.get("/", response_model=List[ScoreScaleOut], include_in_schema=False)
async def list_score_scales(
    subject: Optional[str] = Query(None, description="Ограничить предметом"),
    year: Optional[int] = Query(None, description="Ограничить годом экзамена"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Список шкал перевода: учитель — по своим предметам, админ — по всем."""
    if subject is not None:
        if not await has_subject(session, current_user, subject):
            raise HTTPException(status_code=403, detail="Предмет не назначен пользователю")
        codes: Optional[List[str]] = [subject]
    elif is_admin(current_user):
        codes = None
    else:
        codes = sorted(await teacher_subject_codes(session, current_user))

    stmt = select(ScoreScale)
    settings_stmt = select(ScoreScaleSetting)
    if codes is not None:
        if not codes:
            return []
        stmt = stmt.where(ScoreScale.subject.in_(codes))
        settings_stmt = settings_stmt.where(ScoreScaleSetting.subject.in_(codes))
    if year is not None:
        stmt = stmt.where(ScoreScale.year == year)
        settings_stmt = settings_stmt.where(ScoreScaleSetting.year == year)
    stmt = stmt.order_by(ScoreScale.subject, ScoreScale.year, ScoreScale.primary_score)

    rows = (await session.execute(stmt)).scalars().all()
    settings = (await session.execute(settings_stmt)).scalars().all()

    grouped: Dict[tuple, List[ScoreScale]] = {}
    configured: Dict[tuple, int] = {}
    # Настройка может существовать и без строк (например, пользователь задал
    # максимум до заполнения таблицы), поэтому добавляем её в результат.
    for setting in settings:
        key = (setting.subject, setting.year)
        grouped.setdefault(key, [])
        configured[key] = setting.max_primary_score
    for row in rows:
        grouped.setdefault((row.subject, row.year), []).append(row)

    return [
        _to_out(
            item_subject,
            item_year,
            grouped[(item_subject, item_year)],
            # Если настройки нет, показываем значение из профиля предмета.
            configured.get(
                (item_subject, item_year),
                _profile_max_primary_for(item_subject),
            ),
        )
        for (item_subject, item_year) in sorted(grouped)
    ]


@router.put("", response_model=ScoreScaleOut)
@router.put("/", response_model=ScoreScaleOut, include_in_schema=False)
async def replace_score_scale(
    data: ScoreScaleIn,
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Полностью заменяет шкалу перевода для (предмет, год)."""
    exists = (
        await session.execute(select(Subject.code).where(Subject.code == data.subject))
    ).scalar_one_or_none()
    if exists is None:
        raise HTTPException(status_code=404, detail="Предмет не найден")
    if not await has_subject(session, current_user, data.subject):
        raise HTTPException(status_code=403, detail="Предмет не назначен пользователю")

    # Максимум хранится в настройках шкалы. Если клиент его не передал,
    # используется значение из профиля предмета, а прежняя настройка сбрасывается.
    max_primary = (
        data.max_primary_score
        if data.max_primary_score is not None
        else _profile_max_primary_for(data.subject)
    )
    if max_primary is not None:
        for row in data.rows:
            if row.primary_score > max_primary:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"Первичный балл {row.primary_score} превышает максимум "
                        f"шкалы предмета «{data.subject}» ({max_primary})"
                    ),
                )

    existing = (
        await session.execute(
            select(ScoreScale).where(
                ScoreScale.subject == data.subject,
                ScoreScale.year == data.year,
            )
        )
    ).scalars().all()
    for row in existing:
        await session.delete(row)

    existing_settings = (
        await session.execute(
            select(ScoreScaleSetting).where(
                ScoreScaleSetting.subject == data.subject,
                ScoreScaleSetting.year == data.year,
            )
        )
    ).scalars().all()
    for setting in existing_settings:
        await session.delete(setting)

    # Удаляем прежние строки до вставки новых: иначе уникальность
    # (subject, year, primary_score) сработает на повторном PUT.
    await session.flush()

    for row in data.rows:
        session.add(
            ScoreScale(
                subject=data.subject,
                year=data.year,
                primary_score=row.primary_score,
                test_score=row.test_score,
            )
        )
    if data.max_primary_score is not None:
        session.add(
            ScoreScaleSetting(
                subject=data.subject,
                year=data.year,
                max_primary_score=data.max_primary_score,
            )
        )
    await session.commit()

    log_event(
        "score_scale_updated",
        "шкала перевода обновлена",
        subject=data.subject,
        year=data.year,
        rows=len(data.rows),
        max_primary_score=max_primary,
        username=current_user.username,
    )

    stored = (
        await session.execute(
            select(ScoreScale).where(
                ScoreScale.subject == data.subject,
                ScoreScale.year == data.year,
            )
        )
    ).scalars().all()
    return _to_out(data.subject, data.year, list(stored), max_primary)


@router.get("/convert", response_model=ScoreScaleConvertOut)
async def convert_score(
    subject: str = Query(..., description="Код предмета"),
    year: int = Query(..., description="Год экзамена"),
    primary_score: int = Query(..., ge=0, description="Первичный балл"),
    session: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("teacher")),
):
    """Переводит первичный балл в тестовый по сохранённой шкале."""
    if not await has_subject(session, current_user, subject):
        raise HTTPException(status_code=403, detail="Предмет не назначен пользователю")
    test_score = await convert_primary_score(session, subject, year, primary_score)
    return ScoreScaleConvertOut(
        subject=subject, year=year, primary_score=primary_score, test_score=test_score
    )