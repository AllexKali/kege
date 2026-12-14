# Тестирование KEGE Platform

Статус: **актуально для `v0.20.0` (ветка `main`)**.

Документ описывает, как устроены и как запускаются тесты backend и frontend,
что покрыто, а что нет, и как добавить новый тест. Связанные документы:
[`backend-architecture.md`](backend-architecture.md),
[`frontend-architecture.md`](frontend-architecture.md),
[`../AGENTS.md`](../AGENTS.md), [`../pytest.ini`](../pytest.ini).

---

## 1. Коротко

| Слой | Инструмент | Где лежит | Запуск |
|------|------------|-----------|--------|
| Backend | pytest + pytest-asyncio | `tests/` (46 файлов + `conftest.py`) | `docker compose exec -T web python -m pytest -q` |
| Frontend | Vitest + happy-dom | `frontend/tests/` (20 файлов `*.spec.ts`) | `cd frontend && npm run test` |
| Линтер frontend | ESLint | `frontend/eslint.config.mjs` | `cd frontend && npm run lint` |
| Типы frontend | `vue-tsc` | `frontend/tsconfig.json` | `cd frontend && npx vue-tsc --noEmit` |
| CI | GitHub Actions | `.github/workflows/ci.yml` | На push в `main`, тег `v*`, pull request |

Backend-тесты **требуют PostgreSQL**: без Docker/локального PostgreSQL набор
не запускается. Frontend-тесты работают без backend.

---

## 2. Backend (pytest)

### 2.1. Конфигурация

`pytest.ini`:

```ini
[pytest]
asyncio_mode = auto
asyncio_default_fixture_loop_scope = function
testpaths = tests
```

- `asyncio_mode = auto` — асинхронные тесты и фикстуры не требуют маркера.
- `testpaths = tests` — запуск из корня репозитория.

### 2.2. Тестовая БД

- Отдельная БД `kege_test` на том же PostgreSQL (создаётся автоматически
  фикстурой `_ensure_test_db`).
- Схема создаётся через `Base.metadata.create_all`, **не** через Alembic.
  Поэтому миграции проверяются отдельно: `tests/test_migrations.py` проверяет
  линейность цепочки и единственный head.
- Перед каждым тестом выполняется `drop_all` + `create_all` + базовые роли и
  предметы (`informatics`, `history`, `social_studies`) — тесты изолированы.
- Переменные окружения задаются **до** импорта приложения; значения можно
  переопределить через `TEST_POSTGRES_*`.
- На Windows включается `WindowsSelectorEventLoopPolicy` (asyncpg несовместим
  с Proactor).

### 2.3. Основные фикстуры (`tests/conftest.py`)

| Фикстура | Что делает |
|----------|------------|
| `reset_db` (autouse) | Чистая схема и базовые данные перед каждым тестом |
| `reset_login_throttle` (autouse) | Сбрасывает счётчики защиты от перебора |
| `client` | `httpx.AsyncClient` с `ASGITransport` — запросы в приложение без сети |
| `make_user` | Фабрика пользователя с ролью; учителю сразу выдаётся информатика |
| `auth_headers` | Логин через API → заголовок `Authorization` |
| `admin_headers`, `teacher_headers`, `teacher2_headers`, `student_headers` | Готовые пользователи |
| `seeded_variant` | Мок `fetch_kim_variant` + импорт варианта через API |
| `enrolled_assignment` | Группа → назначение → ученик вступил в группу |

Вспомогательные функции: `get_user_id`, `create_group`,
`get_group_invite_code`, `create_assignment`.

### 2.4. Покрытие по файлам

| Область | Файлы |
|---------|-------|
| Аутентификация и доступ | `test_auth.py`, `test_login_throttle.py`, `test_credentials.py`, `test_users.py`, `test_management.py`, `test_create_superuser.py` |
| Профили учеников | `test_student_profiles.py` |
| Группы | `test_groups.py` |
| Назначения | `test_assignments.py`, `test_assignment_settings.py` |
| Попытки | `test_attempts.py`, `test_attempts_concurrency.py`, `test_trainer_mode.py`, `test_resubmit_part2.py`, `test_simulation_mode.py` |
| Оценивание | `test_grading.py`, `test_grading_strategies.py`, `test_extended_answers.py` |
| Доп. каналы сдачи | `test_submission_config.py`, `test_answer_attachments.py` |
| Проверка Части 2 | `test_reviews.py`, `test_rubrics.py` |
| Аналитика | `test_analytics.py`, `test_analytics_criteria.py`, `test_test_score.py`, `test_mastery.py`, `test_analytics_mastery.py` |
| Варианты/задания/база знаний | `test_constructor.py`, `test_tasks.py`, `test_knowledge.py` |
| Предметы | `test_subjects_isolation.py`, `test_subject_profiles.py`, `test_subject_profiles_api.py`, `test_profile_plugin.py` |
| Медиа и файлы | `test_media.py`, `test_media_s3.py` |
| Шкалы | `test_score_scales.py` |
| Календарь | `test_calendar_events.py` |
| Импорт ФИПИ | `test_fipi_bank_api.py`, `test_fipi_import.py` |
| Инфраструктура | `test_health.py`, `test_docs.py`, `test_logging.py`, `test_business_log.py`, `test_stage2_events.py`, `test_migrations.py` |

### 2.5. Запуск

```bash
# Все тесты (backend в Docker)
docker compose exec -T web python -m pytest -q

# Один файл
docker compose exec -T web python -m pytest tests/test_attempts.py -q

# Один тест
docker compose exec -T web python -m pytest tests/test_attempts.py -k test_submit_attempt

# Локально (PostgreSQL на localhost)
pytest -q
```

Сетевые вызовы к kompege.ru и ФИПИ в тестах замоканы. Тестовая БД не трогает
dev-данные.

### 2.6. Как добавить тест

1. Новый эндпоинт → новый файл `tests/test_<domain>.py` или расширение
   существующего.
2. Используйте `client`, `admin_headers`/`teacher_headers`/`student_headers` и
   доменные фикстуры из `conftest.py`.
3. Проверяйте не только успешный сценарий, но и:
   - `401/403` для чужого/неавторизованного доступа (IDOR),
   - `422` для неверных данных,
   - `409/400` для конфликтов состояния (попытка уже сдана, лимит попыток).
4. Не ходите в реальную сеть: мокайте `fetch_kim_variant`, ФИПИ-источник и S3
   (см. существующие тесты).
5. Для новых миграций достаточно, чтобы `test_migrations.py` прошёл: цепочка
   остаётся линейной, head один.

---

## 3. Frontend (Vitest)

### 3.1. Конфигурация

`frontend/vitest.config.ts`:

- окружение `happy-dom`;
- `include: ['tests/**/*.spec.ts']`;
- alias `~`/`@` → `frontend/app`;
- `import.meta.client = true` / `import.meta.server = false`.

Nuxt-рантайм не поднимается: тестируются модули с явными импортами и
компоненты через `@vue/test-utils`.

### 3.2. Что покрыто

| Файл | Проверяет |
|------|-----------|
| `answerWidgets.spec.ts` | Кодирование/декодирование ответов Части 1 |
| `answerComponents.spec.ts` | Виджеты `Answer*` |
| `answerExtended.spec.ts` | Ответ Части 2 |
| `taskSpec.spec.ts` | Валидация задания и пресеты `scoring_config` |
| `variantDocument.spec.ts` | Файл обмена `kege-variant/1` |
| `richText.spec.ts` | Нормализация HTML редактора |
| `mathFormula.spec.ts` | LaTeX ↔ MathLive |
| `sanitize.spec.ts` | Санитизация HTML и рендер формул |
| `useResolvedHtml.spec.ts` | HTML задания с формулами |
| `stimulus.spec.ts` | Общее условие |
| `review.spec.ts`, `reviewImageViewer.spec.ts` | Проверка Части 2 |
| `examTimer.spec.ts`, `examStation.spec.ts` | Таймер и логика станции КЕГЭ |
| `attemptDraftStorage.spec.ts` | Черновики в localStorage |
| `connectionKeepalive.spec.ts` | Периодический health-check |
| `httpRetry.spec.ts` | Политика повторов |
| `homework.spec.ts` | ДЗ в календаре |
| `mastery.spec.ts` | Расчёт отчёта mastery |
| `subjectColors.spec.ts` | Цвета предметов |

### 3.3. Запуск

```bash
cd frontend
npm run test         # vitest run
npm run test:watch   # vitest
```

Для одного файла: `npx vitest run tests/examTimer.spec.ts`.

---

## 4. CI (GitHub Actions)

`.github/workflows/ci.yml` запускается на push в `main`, тег `v*` и pull
request. Джобы:

| Джоба | Что делает |
|-------|------------|
| `backend` | PostgreSQL 16 service → `pip install -r requirements*.txt` → `pytest -q -p no:warnings` |
| `frontend` | Node 24 → `npm ci` → `npm run lint` → `npx vue-tsc --noEmit` → `npm run build` |
| `compose` | `docker compose config` для prod и dev+monitoring, валидация Grafana-дашбордов, Alloy-конфига и nginx |

**Frontend-тесты (Vitest) в CI не запускаются** — только lint, типы и сборка.
Если нужен полный паритет с локальным прогоном, добавьте `npm run test` в
джобу `frontend` (это изменение workflow, а не кода приложения).

`deploy.yml` по тегу `v*` или вручную сначала вызывает CI (`workflow_call`), и
только после успеха деплоит на self-hosted runner.

---

## 5. Что не покрыто / ограничения

- Frontend-тесты не входят в CI (см. §4).
- Backend-тесты используют `Base.metadata.create_all`, а не миграции; сама
  цепочка проверяется `test_migrations.py` (единственный head, линейность), но
  данные из старых миграций не прогоняются.
- Тестам нужен PostgreSQL: без него backend-набор не запускается.
- S3 тестируется с фейковым boto3-клиентом (`test_media_s3.py`), а не с
  реальным бакетом.
- Внешние источники (kompege.ru, ege.fipi.ru) в тестах замоканы.
- Нет E2E-тестов браузера (Playwright и т.п.); станция КЕГЭ проверяется
  юнит-тестами логики и вручную.
- Нагрузочных тестов нет.
