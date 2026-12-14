# AGENTS.md

## Обзор репозитория и структура

- **Backend (`/app`)**: FastAPI, SQLAlchemy 2 (async), Alembic, PostgreSQL 16, JWT. Точка входа `app/main.py` (`app.main:app`).
- **Frontend (`/frontend`)**: Nuxt 4, Nuxt UI v4 (Tailwind CSS), Vue 3 SPA, Vitest. Обращается к backend напрямую через `NUXT_PUBLIC_API_BASE` (в dev на backend включён CORS).
- **Monitoring (`/monitoring`)**: Grafana Alloy → Loki → Grafana; Alloy собирает JSON-логи контейнеров `kege_*`.
- **Nginx (`/nginx`)**: обратный прокси и SSL-терминация для продакшн-стека (`docker-compose.prod.yml`).
- **Миграции (`/migrations/versions`)**: линейная цепочка Alembic (проверяется `tests/test_migrations.py` — один head, без ветвлений и merge-ревизий). Head в `main` — `b1c2d3e4f5a6`.
- **Тесты (`/tests`)**: 46 файлов pytest (плюс `conftest.py`). Frontend-тесты лежат в `frontend/tests/` (`*.spec.ts`, 20 файлов).
- **Документация (`/docs`)**: `documentation-index.md`, `business-domain.md`, `backend-architecture.md`, `frontend-architecture.md`, `api-overview.md`, `business-events.md`, `analytics-mastery.md`, `data-model.md`, `answer-types.md`, `student-submissions.md`, `media-storage.md`, `fipi-bank-parsing.md`, `testing.md`. Сначала читайте индекс. Проектная документация ведётся на русском; имена файлов, пути API, имена классов и технические идентификаторы остаются английскими.

## Команды проверки и работы

### Backend (`/app`, `/tests`)

- Запуск всех тестов: `docker compose exec -T web python -m pytest -q` (локально — `pytest -q` при PostgreSQL на `POSTGRES_HOST=localhost`).
- Один файл/тест: `docker compose exec -T web python -m pytest tests/test_attempts.py -k test_submit_attempt`
- Наполнить БД (роли + администратор `admin`/`admin123`): `docker compose exec -T web python seed.py`
- Создать миграцию Alembic: `docker compose exec web alembic revision --autogenerate -m "description"` (миграции применяются автоматически при старте контейнера `web`).
- Применить миграции: `docker compose exec web alembic upgrade head`
- Проверить цепочку: `docker compose exec web alembic heads`
- Тестовая БД: `kege_test` (создаётся автоматически). Тесты используют `Base.metadata.create_all`, а не Alembic; миграции проверяются `tests/test_migrations.py`.
- Тестам нужен PostgreSQL: без Docker/PostgreSQL backend-набор не запускается.

### Frontend (`/frontend`)

- Полный локальный порядок команд: `npm run lint` → `npx vue-tsc --noEmit` (или `npm run typecheck`) → `npm run test` → `npm run build`. CI сейчас выполняет только lint → typecheck → build (Vitest в CI не входит).
- Dev-сервер: `cd frontend && npm run dev` (http://localhost:3000; обращается к backend по `NUXT_PUBLIC_API_BASE`, по умолчанию `http://localhost:8000`).
- Юнит/виджет-тесты: `cd frontend && npm run test`
- Rich-текст и формулы собираются Nuxt'ом — отдельного шага синхронизации статики нет. Редактор — `@nuxt/ui` `UEditor` (TipTap/ProseMirror, обёртка `app/components/RichTextEditor.vue`); формулы используют `mathlive` (кастомный элемент `<math-field>`, объявлен через `vue.compilerOptions.isCustomElement`) и `katex`. Иконки берутся офлайн из `@iconify-json/lucide` (`icon.provider = 'none'`, `clientBundle.scan` расширен на `.vue`/`.ts`/`.js` в `nuxt.config.ts`). Каталоги `frontend/public/tinymce` и `frontend/public/katex` не используются.
- CI: `.github/workflows/ci.yml` запускает backend pytest на PostgreSQL 16 и frontend lint/typecheck/build (плюс проверку compose, Grafana-дашбордов, Alloy и конфигурации nginx).

## Особенности Docker и рабочего окружения

- **Обязателен профиль**: сервис `frontend` объявлен под профилем `frontend`. Все compose-команды, затрагивающие его, должны включать `--profile frontend` (например, `docker compose --profile frontend up -d --build`, `docker compose --profile frontend stop`).
- **Различия hot reload**:
  - исходники Python (`./app`) смонтированы в `kege_web`; Uvicorn перезапускается автоматически. Пересборка (`docker compose build web`) нужна только при изменении `requirements*.txt` или `Dockerfile`;
  - исходники frontend **компилируются в Docker-образ**. После правок в `frontend/` нужна `docker compose --profile frontend build frontend` либо запуск `npm run dev` на хосте.
- **Коллизия порта 3000**: `npm run dev` на хосте конфликтует с контейнером `kege_frontend` на порту 3000. Сначала остановите контейнер (`docker compose stop frontend`).
- **Dev-стек**: backend + PostgreSQL через `docker compose up -d`; мониторинг опционально через `-f docker-compose.monitoring.yml`.
- **Prod-стек**: `docker-compose.prod.yml` + nginx, единый origin (HTTPS 443). `DOCS_ENABLED=false` отключает `/docs`, `/redoc`, `/openapi.json`.

## Архитектура и системные «грабли»

### Запуск приложения (`app/main.py`)

- `create_app(*, docs_enabled=None)` собирает приложение; `app = create_app()` — экземпляр для uvicorn.
- Lifespan загружает профили предметов из БД (`load_profiles_from_db`), чистит кэш kompege и запускает монитор просроченных попыток.
- Монитор просроченных попыток работает раз в 10 с под advisory-блокировкой PostgreSQL `0x4B4547455F415454` (`"KEGE_ATT"`), обрабатывает пачки по 50 (не более 200 за тик).
- Зарегистрирован 21 роутер (все смонтированы под `/api/v1`): `auth`, `users`, `student_profiles`, `groups`, `assignments`, `attempts`, `answer_attachments`, `analytics`, `analytics_mastery`, `tasks`, `constructor`, `subjects`, `knowledge`, `stimuli`, `media`, `rubrics`, `reviews`, `notifications`, `score_scales`, `calendar`, `files`. Общие префиксы: `tasks`/`constructor`/`rubrics` на `/api/v1/tasks`, `analytics`/`analytics_mastery` на `/api/v1/analytics`, `attempts`/`answer_attachments` на `/api/v1/attempts`. `GET /health` проверяет БД.
- Обработчик `DBAPIError` превращает `LockNotAvailableError`/`DeadlockDetectedError` (`lock_timeout`) и `QueryCanceledError` (`statement_timeout`) в HTTP `503` с заголовком `Retry-After` (1 с и 2 с соответственно) вместо сырого `500`.

### Конфигурация (`app/core/config.py`)

- `Settings(BaseSettings)` читает `.env` (UTF-8, `extra="ignore"`). `SECRET_KEY` обязателен.
- Важные значения по умолчанию: `DB_POOL_SIZE=5`, `DB_MAX_OVERFLOW=10`, `DB_LOCK_TIMEOUT_MS=5000`, `DB_STATEMENT_TIMEOUT_MS=120000`, `DB_IDLE_IN_TRANSACTION_TIMEOUT_MS=60000`, `ACCESS_TOKEN_EXPIRE_MINUTES=1440`, `MEDIA_MAX_BYTES=20971520` (20 МБ), `REMOTE_FILE_CACHE_TTL_SECONDS=604800` (7 дней). `WEB_CONCURRENCY` (по умолчанию 2) задаётся в Dockerfile/uvicorn, это не поле `Settings`.
- `CORS_ORIGINS` — список через запятую.

### База данных (`app/core/database.py`)

- `create_async_engine` с `pool_pre_ping`, размерами пула и `server_settings` (`application_name=kege-api`, `lock_timeout`, `statement_timeout`, `idle_in_transaction_session_timeout`).
- `AsyncSessionLocal` с `expire_on_commit=False`; `get_db()` отдаёт сессию и закрывает её.
- Автокоммита нет: эндпоинты вызывают `session.commit()` явно.

### Аутентификация и авторизация

- JWT через `OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")`; `sub = username`, срок 24 ч.
- `get_current_user` загружает роли через `selectinload`; заблокированный пользователь → `403`.
- `require_role("teacher")` пропускает и `teacher`, и `admin`.
- Хелперы доступа в `app/api/access.py`: `is_admin`, `teacher_subject_codes`, `has_subject`, `can_access_variant`, `can_access_student`, `can_manage_stimulus`, `can_manage_task`, `can_edit_task`.
- `can_access_student`: admin ИЛИ сам ученик ИЛИ `created_by_id == current_user.id` ИЛИ ученик состоит в группе, принадлежащей учителю. Это основная защита от IDOR.
- Ограничение входа **in-memory на процесс**: 5 неудач на логин / 20 на IP за 300 с, блокировка 300 с. Между воркерами uvicorn не разделяется. В продакшн-стеке `LOGIN_IP_MAX_ATTEMPTS` по умолчанию **200** (`docker-compose.prod.yml`), в коде/dev — **20**.
- Хеширование паролей (bcrypt) выполняется в `ThreadPoolExecutor` (`max(2, min(4, cpu_count))`) через `verify_password_async` / `get_password_hash_async`, чтобы не блокировать event loop.

### Оценивание (`app/core/grading.py`)

- Обычное задание = 1 первичный балл. Задания 26 и 27 = 2 первичных балла; частичный зачёт (1) при верном одном из двух значений.
- `normalize()` приводит к нижнему регистру, схлопывает пробелы/табы/переводы строк и литеральный `\n`, обрезает края.
- Реестр стратегий через `@register_strategy(name)`: `exact`, `positional`, `set`, `per_value`. `scoring_config.strategy` перекрывает легаси-путь информатики.
- Статусы: `correct`, `partial`, `incorrect`, `на_проверке`. Часть 2 всегда проверяется вручную; Часть 1 всегда автоматически, даже при `submission_config.review_policy = manual` (файлы/код/комментарии носят рекомендательный характер и не блокируют балл).
- `task_max_points_for()` и `task_max_points()` используются проверкой, аналитикой и редактированием заданий.
- Валидация `answer_type` / `answer_spec` / `scoring_config` / `key` — в `app/schemas/answer_spec.py` (`validate_task_config`).

### Попытки и назначения

- `assignments` адресуются ровно одной цели: группа XOR ученик (массовое назначение допускает несколько).
- Правила времени: `start_time < soft_deadline < deadline`; `soft_deadline` рекомендательный, `deadline` жёсткий. `duration_minutes` (если задана) ограничивает попытку от её начала.
- `POST /api/v1/attempts/start` проверяет членство в цели, `start_time`, автоматически закрывает просроченные попытки, проверяет `deadline`, соблюдает `max_attempts`, продолжает незавершённую попытку вместо создания дубля и берёт advisory xact lock (`kege:attempt-start`) от конкурентных стартов.
- В режиме `trainer` ответы предыдущей попытки копируются как `incorrect`, чтобы ученик мог их переработать; поштучный `check` разрешён только в `trainer`.
- `simulation` — режим «Станция КЕГЭ»: `POST /start` и проверка работают как в `exam` (без копирования ответов и без `/check`). Ответы назначения содержат `external_kim` для шапки станции. Станция живёт в `frontend/app/pages/exam/[assignmentId].vue` (без layout; регистрация → инструкция → подтверждение → код активации `1597` → экзаменационная оболочка → результаты).
- `POST /submit` идемпотентен: если `finished_at` уже задан, возвращается сохранённый результат. Пустые ответы удаляются.
- `PUT /answers` сохраняет черновик; для завершённой попытки работает только при `allow_resubmit_part2` и только для Части 2 (старая проверка удаляется, ответ снова уходит в `на_проверке`).
- `finalize_expired_attempts()` ставит `finished_at = min(deadline, started_at + duration_minutes)` (не текущее время) и используется монитором, стартом, разбором попытки и аналитикой.
- Решения никогда не показываются в режиме `trainer`; видимость ученику управляется `show_answers`, `show_solution`, `solution_from_attempt`, `show_review`.

### Задания, варианты и предметы

- Предмет — основная граница изоляции: учитель видит только назначенные предметы (`user_subjects`), администратор — все активные. Предмет варианта неизменяем; задания можно добавлять только того же предмета.
- `is_free_response = true` означает standalone-задание со свободной структурой (без ограничений профиля предмета, любой тип ответа, собственная проверка). Несмотря на название, это не только Часть 2. Может использоваться в базе знаний и добавляться в варианты.
- Видимость варианта: admin — все; teacher — публичные (`is_public`) + свои; student — только через попытку.
- `kb_number` — `max + 1` по предмету (`app/services/numbering.py`), защищён уникальным индексом; при конкурентном создании теоретически возможна коллизия.
- `app/subjects/` содержит встроенные профили (`informatics`, `history`, `social_studies`) и переопределения из БД (`subject_profiles`, `subject_task_settings`). Не ветвите основную логику по коду предмета — расширяйте профиль/реестр.
- Три роутера делят префикс `/api/v1/tasks` (`tasks`, `constructor`, `rubrics`); FastAPI объединяет их по путям.

### Импорт, медиа и файлы

- `import_kim_to_db()` проверяет `external_kim` до сетевого вызова; `force_refresh=True` пересобирает вариант. Задания 19–21 (информатика) группируются под `Stimulus`.
- Внешние файлы kompege кэшируются в `MEDIA_ROOT/remote-cache` с TTL 7 дней; один общий `httpx.AsyncClient` на процесс.
- Импорт открытого банка ФИПИ (`app/services/fipi_importer.py` + `app/services/fipi_source.py`, парсер `scripts/fipi_bank_parser.py`, CLI `scripts/fipi_import.py`, документация `docs/fipi-bank-parsing.md`): дедупликация по GUID ФИПИ (`Task.external_guid`) и по хэшу содержимого стимула, автопроверяемые задания импортируются черновиками (`is_published=False`) в тематический вариант (`source='fipi'`) или в базу знаний; публикация в БЗ происходит после заполнения ключей (`POST /api/v1/tasks/variants/{id}/publish`).
- Загрузки медиа валидируются по белому списку MIME, белому списку расширений и лимиту 20 МБ; имена на диске — UUID (защита от path traversal); активные типы отдаются как `attachment`.
- `MEDIA_STORAGE_BACKEND` выбирает `local` (том `MEDIA_ROOT`) или `s3` (S3-совместимое хранилище, например Beget). `store_media`/`read_media`/`delete_media_file` асинхронные и выбирают бэкенд по `MediaAsset.storage_backend`, поэтому старые локальные файлы остаются читаемыми после переключения. Вызовы S3 идут через кэшированный boto3-клиент в `anyio.to_thread`. Настройка — `docs/media-storage.md`.
- Архивы вариантов собираются по требованию; доступ проверяется по варианту.

### Логирование и бизнес-события

- JSON-логи через `app/core/logging.py` + `app/core/logging_config.json`, передаются uvicorn через `--log-config`; Alloy → Loki → Grafana.
- `log_event("event_name", "description", key=value, ...)` в `app/core/business_log.py` пишет структурированные бизнес-события (`attempt_submitted`, `kim_imported`, `review_completed` и др.). Полный каталог — `docs/business-events.md` (сводка — `docs/business-domain.md` §11.2).

## Соглашения

- Docstring'и и пользовательские сообщения API — на русском, так и оставляйте.
- Новый эндпоинт → новый тестовый файл или расширение существующего в `tests/`.
- Новая модель → миграция Alembic → обновление `docs/data-model.md`.
- Новый тип ответа → `app/schemas/answer_spec.py` → компонент ввода на frontend → обновление `docs/answer-types.md`.
- Новая стратегия проверки → `@register_strategy` в `app/core/grading.py` → тест в `tests/test_grading_strategies.py`.
- Время в БД — **naive UTC** (`datetime.utcnow`). Frontend конвертирует через `frontend/app/utils/datetime.ts`; любой новый клиент обязан делать так же.

## Ветки и релизы

- `main` — релиз `v0.20.0` (длительность экзамена в назначении, переход из аналитики к проверке, станция КЕГЭ: полноэкранный режим, «Очистить» и вертикальный список заданий), head миграций `b1c2d3e4f5a6` (цепочка: `c1d2e3f4a5b6` → `c9d0e1f2a3b4` → `d0e1f2a3b4c5` → `a1b2c3d4e5f7` → `b2c3d4e5f6a8` → `b1c2d3e4f5a6`).
- `tutor-cabinet-phase-1` — кабинет репетитора phase 1 (API, схемы, 7 новых таблиц, миграция `d1a2b3c4e5f6`, черновик `docs/tutor-cabinet.md`). **Не влит в `main`.** Документируется как следующий этап.
- Теги `v0.21.0`–`v0.25.6` требуют отдельной сверки: в этом рабочем каталоге нельзя надёжно определить их принадлежность к `main` или `tutor-cabinet-phase-1` без git-истории. См. `docs/documentation-index.md` §6.
- Держите `v0.20.0` на `main`.

## Известные ограничения

- Naive UTC в БД; отдельной колонки часового пояса нет.
- Ограничение входа хранится в памяти процесса (без Redis).
- Нет фоновой очереди: импорт КИМ и тяжёлая аналитика выполняются внутри HTTP-запроса.
- `kb_number` — счётчик, а не sequence.
- `app/models/models.py` — один модуль примерно на 1130 строк.
- Нет версионирования заданий, кэша аналитики и rate limit вне входа.
- Уведомления только внутри приложения (`/api/v1/notifications`: список, `POST /{id}/read`, `POST /read-all`); внешних push/email нет.
- `editor.md` и `llms*.txt` — сторонние/служебные файлы, не проектная документация.
