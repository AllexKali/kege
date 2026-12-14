# Архитектура backend KEGE Platform

Статус: **актуально для основной ветки `main` (тег `v0.20.0`, head миграций `a1b2c3d4e5f7`)**.  
Документ описывает backend как он есть в коде, а не проектное видение. Кабинет репетитора в `main` отсутствует: его код живёт в ветке `tutor-cabinet-phase-1`.

Аудитория: разработчики, системные аналитики, тестировщики, девопсы.  
Связанные документы: [`business-domain.md`](business-domain.md), [`data-model.md`](data-model.md), [`answer-types.md`](answer-types.md), [`documentation-index.md`](documentation-index.md), [`../README.md`](../README.md), [`../DEPLOY.md`](../DEPLOY.md), [`../RUNBOOK.md`](../RUNBOOK.md).

---

## 1. Назначение и границы документа

Документ отвечает на вопросы:

- как устроен backend и из каких слоёв он состоит;
- как добавить роутер, модель, миграцию, тип ответа или стратегию проверки;
- где проверяются права доступа и как не допустить IDOR;
- как выполняется импорт КИМ, прохождение попытки, проверка и аналитика;
- как работают фоновые задачи, логирование и бизнес-события;
- как устроены тесты и что они покрывают;
- какие есть ограничения и технический долг.

Frontend описан отдельно в [`frontend-architecture.md`](frontend-architecture.md); здесь — только точки интеграции.

---

## 2. Технологический стек

| Компонент | Версия / библиотека | Назначение |
|-----------|---------------------|------------|
| Язык | Python 3.12 | Runtime backend |
| Web-фреймворк | FastAPI ≥ 0.110 | HTTP API, зависимости, OpenAPI |
| ASGI-сервер | Uvicorn ≥ 0.28 (`[standard]`) | Запуск приложения, несколько воркеров |
| ORM | SQLAlchemy ≥ 2.0.28 (async) | Модели, сессии, запросы |
| Драйвер БД | asyncpg ≥ 0.29 | Асинхронное подключение к PostgreSQL |
| БД | PostgreSQL 16 | Основное хранилище |
| Миграции | Alembic ≥ 1.13 | История схемы |
| Валидация | Pydantic v2, pydantic-settings | Схемы запросов/ответов, настройки |
| JWT | python-jose[cryptography] | Подпись и проверка токенов |
| Пароли | passlib[bcrypt], bcrypt 4.0.x | Хеширование |
| HTTP-клиент | httpx ≥ 0.27 | Запросы к kompege.ru |
| S3 | boto3 ≥ 1.36 | Объектное хранилище медиа (опционально) |
| Формы/файлы | python-multipart | Загрузка файлов |
| Тесты | pytest ≥ 8, pytest-asyncio ≥ 0.23 | Автотесты |
| Логи | JSON-форматтер + uvicorn `--log-config` | Структурированные логи |
| Мониторинг | Grafana Alloy → Loki → Grafana | Сбор и визуализация |

---

## 3. Общая схема

```
Браузер (Nuxt SPA)
      │  HTTPS / JSON / JWT
      ▼
Nginx (prod)  ──►  Uvicorn (N воркеров)
                      │
                      ├─► FastAPI-приложение (app/main.py)
                      │      ├─ routers (app/api/*)
                      │      ├─ dependencies (deps.py, access.py)
                      │      ├─ services (app/services/*)
                      │      ├─ core (config, database, grading, security, logging)
                      │      └─ subjects (профили предметов)
                      │
                      ├─► PostgreSQL 16
                      │      └─ Alembic-миграции при старте
                      │
                      ├─► MEDIA_ROOT (том kege_media) / S3-бакет
                      │      ├─ загруженные файлы
                      │      └─ remote-cache (файлы kompege.ru, TTL 7 дней; всегда локально)
                      │
                      └─► kompege.ru (httpx, импорт КИМ и файлов)
```

В dev-режиме frontend (`npm run dev`, порт 3000) обращается к backend напрямую (`localhost:8000`). В prod оба сервиса стоят за nginx на одном origin.

---

## 4. Структура репозитория

```
app/
├── main.py                     # create_app(), lifespan, монитор попыток, health
├── api/
│   ├── access.py               # правила доступа (не роутер)
│   ├── deps.py                 # get_current_user, require_role
│   ├── auth.py                 # вход, профиль, смена пароля
│   ├── users.py                # пользователи, массовое создание, предметы
│   ├── student_profiles.py     # источники и профиль ученика
│   ├── groups.py               # группы и инвайт-коды
│   ├── assignments.py          # назначения (одиночные и массовые)
│   ├── attempts.py             # старт, черновик, сдача, проверка, разбор
│   ├── answer_attachments.py   # вложения сдачи ученика (файлы к ответу)
│   ├── analytics.py            # аналитика по всем срезам
│   ├── analytics_mastery.py    # успешность по номерам заданий
│   ├── tasks.py                # импорт КИМ, варианты, вложения, правка задания
│   ├── constructor.py          # конструктор вариантов
│   ├── knowledge.py            # база знаний заданий, импорт ФИПИ/kompege
│   ├── subjects.py             # справочник предметов и переопределения
│   ├── stimuli.py              # общие условия
│   ├── media.py                # загрузка/раздача/удаление медиа
│   ├── files.py                # файлы заданий и архив варианта
│   ├── rubrics.py              # рубрики заданий
│   ├── reviews.py              # ручная проверка Части 2
│   ├── notifications.py        # лента уведомлений
│   ├── score_scales.py         # шкалы перевода
│   └── calendar.py             # календарь и повторения
├── core/
│   ├── config.py               # Settings (env)
│   ├── database.py             # engine, AsyncSessionLocal, get_db
│   ├── security.py             # bcrypt, JWT, генерация паролей
│   ├── grading.py              # легаси-проверка + реестр стратегий
│   ├── mastery.py              # математика отчёта «успешность по номерам»
│   ├── checksum.py             # контрольная сумма ответов попытки
│   ├── business_log.py         # log_event()
│   ├── logging.py              # JsonFormatter
│   ├── logging_config.json     # конфиг uvicorn
│   └── login_throttle.py       # защита от перебора
├── models/
│   └── models.py               # все SQLAlchemy-модели (~1130 строк)
├── schemas/
│   ├── answer_spec.py          # answer_spec, scoring_config, валидация
│   ├── submission.py           # submission_config (доп. каналы сдачи)
│   ├── notification.py         # уведомления
│   ├── user.py                 # пользователи, токены, предметы
│   ├── student_profile.py      # профиль ученика
│   ├── review.py               # проверка Части 2
│   ├── rubric.py               # рубрики
│   └── score_scale.py          # шкалы
├── services/
│   ├── kege_importer.py        # импорт КИМ с kompege.ru
│   ├── fipi_importer.py        # импорт заданий ФИПИ (дедупликация, черновики)
│   ├── fipi_source.py          # источник ФИПИ (парсер банка)
│   ├── file_service.py         # скачивание/кэш файлов, архив варианта
│   ├── media_service.py        # хранилище медиа: local / S3
│   ├── submission_config.py    # слияние и нормализация конфига сдачи
│   ├── attempt_finalizer.py    # закрытие просроченных попыток
│   └── numbering.py            # номера в базе знаний
└── subjects/
    ├── base.py                 # SubjectProfile, TaskSpec
    ├── __init__.py             # реестр профилей, загрузка из БД
    ├── informatics/            # профиль информатики
    ├── history/                # профиль истории
    └── social_studies/         # профиль обществознания

migrations/versions/            # Alembic-миграции (линейная цепочка)
tests/                          # pytest (46 файлов + conftest.py)
frontend/                       # Nuxt 4 SPA
monitoring/                     # Alloy, Grafana, Loki
nginx/                          # reverse proxy (prod)
```

---

## 5. Запуск приложения и жизненный цикл

### 5.1. Точка входа

`app/main.py`:

- `create_app(*, docs_enabled=None)` собирает FastAPI-приложение;
- `app = create_app()` — экземпляр для uvicorn (`app.main:app`);
- версия OpenAPI — `1.0.0` (не путать с релизным тегом `v0.20.0`);
- `docs_enabled` управляет `/docs`, `/redoc`, `/openapi.json`; в проде `DOCS_ENABLED=false`;
- CORS настраивается из `settings.cors_origins_list`;
- подключены 21 роутер (см. раздел 9);
- `GET /` — приветствие;
- `GET /health` — проверка БД (`SELECT 1`), при ошибке `503`.

### 5.2. Lifespan

При старте:

1. **Загрузка профилей предметов из БД** (`load_profiles_from_db`). Ошибка чтения не мешает запуску: остаются встроенные профили.
2. **Очистка устаревшего кэша kompege** (`prune_remote_cache`).
3. **Запуск фонового монитора** `_monitor_expired_attempts()`.

При остановке:

1. Монитор отменяется.
2. Закрывается общий `httpx.AsyncClient`.

### 5.3. Фоновый монитор просроченных попыток

- Период: `EXPIRED_ATTEMPTS_CHECK_SECONDS` (по умолчанию 10 с).
- Ключ advisory-блокировки: `0x4B4547455F415454` (`"KEGE_ATT"`).
- Монитор запускается в каждом процессе uvicorn, но работает только тот, кто захватил блокировку.
- Обработка идёт пачками по `EXPIRED_ATTEMPTS_BATCH_SIZE` (50), не более `EXPIRED_ATTEMPTS_MAX_PER_RUN` (200) за тик.
- Блокировка удерживается на физическом соединении, а коммиты идут через отдельную `AsyncSession`.
- Ошибка логируется, цикл продолжается.

Это защищает от ситуации, когда массовое закрытие сотен попыток блокирует строки и ученики не могут сохранить ответ.

---

## 6. Конфигурация

`app/core/config.py` — `Settings(BaseSettings)`, читает `.env` (UTF-8, `extra="ignore"`).

| Переменная | По умолчанию | Назначение |
|------------|--------------|------------|
| `POSTGRES_USER` | `postgres` | Пользователь БД |
| `POSTGRES_PASSWORD` | `postgres` | Пароль БД |
| `POSTGRES_HOST` | `localhost` | Хост БД |
| `POSTGRES_PORT` | `5432` | Порт БД |
| `POSTGRES_DB` | `kege` | Имя БД |
| `SECRET_KEY` | — (обязательна) | Подпись JWT |
| `ALGORITHM` | `HS256` | Алгоритм JWT |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `1440` | Время жизни токена (24 ч) |
| `DB_POOL_SIZE` | `5` | Размер пула |
| `DB_MAX_OVERFLOW` | `10` | Переполнение пула |
| `DB_POOL_TIMEOUT` | `10` | Ожидание соединения, с |
| `DB_POOL_RECYCLE` | `1800` | Пересоздание соединения, с |
| `DB_LOCK_TIMEOUT_MS` | `5000` | `lock_timeout` PostgreSQL |
| `DB_STATEMENT_TIMEOUT_MS` | `120000` | `statement_timeout` |
| `DB_IDLE_IN_TRANSACTION_TIMEOUT_MS` | `60000` | Закрытие забытых транзакций |
| `EXPIRED_ATTEMPTS_CHECK_SECONDS` | `10` | Период монитора |
| `EXPIRED_ATTEMPTS_BATCH_SIZE` | `50` | Размер пачки |
| `EXPIRED_ATTEMPTS_MAX_PER_RUN` | `200` | Лимит за тик |
| `SQL_ECHO` | `False` | Логировать SQL |
| `CORS_ORIGINS` | `localhost:3000/3001` | Разрешённые origin |
| `DOCS_ENABLED` | `True` | Интерактивная документация |
| `MEDIA_ROOT` | `media` | Каталог медиа |
| `MEDIA_STORAGE_BACKEND` | `local` | `local` или `s3` |
| `S3_ENDPOINT_URL` | — | URL S3-хранилища |
| `S3_REGION` | `ru-1` | Регион подписи SigV4 |
| `S3_BUCKET` | — | Имя бакета |
| `S3_ACCESS_KEY` | — | Access key |
| `S3_SECRET_KEY` | — | Secret key |
| `S3_PREFIX` | `media` | Префикс ключей в бакете |
| `S3_PUBLIC_BASE_URL` | — | Зарезервировано; публичные ссылки отключены |
| `S3_ADDRESSING_STYLE` | `path` | `path` или `virtual` |
| `MEDIA_MAX_BYTES` | `20971520` (20 МБ) | Лимит файла |
| `MEDIA_ALLOWED_TYPES` | список MIME | Белый список типов |
| `MEDIA_ALLOWED_EXTENSIONS` | список расширений | Белый список расширений |
| `REMOTE_FILE_CACHE_ENABLED` | `True` | Кэш файлов kompege |
| `REMOTE_FILE_CACHE_TTL_SECONDS` | `604800` (7 дней) | TTL кэша |
| `LOGIN_PROTECTION_ENABLED` | `True` | Защита от перебора |
| `LOGIN_MAX_ATTEMPTS` | `5` | Неудач на логин |
| `LOGIN_IP_MAX_ATTEMPTS` | `20` (в коде/dev); `200` в `docker-compose.prod.yml` | Неудач на IP |
| `LOGIN_WINDOW_SECONDS` | `300` | Окно |
| `LOGIN_LOCKOUT_SECONDS` | `300` | Блокировка |
| `WEB_CONCURRENCY` | `2` (в Dockerfile) | Число воркеров uvicorn |

Секреты в проде задаются через `.env` / окружение, не коммитятся. `SECRET_KEY` обязателен: без него приложение не стартует.

---

## 7. Слой базы данных

### 7.1. Движок и сессии

`app/core/database.py`:

```python
engine = create_async_engine(
    settings.database_url_async,
    pool_pre_ping=True,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_timeout=settings.DB_POOL_TIMEOUT,
    pool_recycle=settings.DB_POOL_RECYCLE,
    connect_args={"server_settings": {
        "application_name": "kege-api",
        "lock_timeout": "5000ms",
        "statement_timeout": "120000ms",
        "idle_in_transaction_session_timeout": "60000ms",
    }},
)
AsyncSessionLocal = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
```

- `get_db()` — FastAPI-зависимость, отдаёт `AsyncSession` и закрывает её после запроса.
- `expire_on_commit=False` — после `commit()` объекты остаются доступными без повторного запроса.
- Автокоммита нет: каждый эндпоинт сам вызывает `session.commit()`.
- `pool_pre_ping` и `pool_recycle` переживают перезапуск PostgreSQL.

### 7.2. Модели

Все модели — в `app/models/models.py`, наследуют `Base(DeclarativeBase)`.

Ключевые группы:

| Группа | Модели |
|--------|--------|
| Пользователи | `Role`, `User`, `user_roles`, `Notification` |
| Предметы | `Subject`, `SubjectProfileRecord`, `SubjectTaskSetting`, `UserSubject` |
| Группы | `Group`, `group_students`, `StudentSource`, `StudentProfile` |
| Задания | `Task`, `TaskFile`, `MediaAsset`, `Stimulus` |
| Варианты | `TestTemplate`, `TestTemplateTask` |
| Назначения | `Assignment` |
| Попытки | `TestAttempt`, `AttemptTaskConfig`, `StudentAnswer`, `AnswerAttachment` |
| Проверка | `Rubric`, `RubricCriterion`, `Review`, `ReviewCriterionScore`, `ReviewAnnotation` |
| Шкалы | `ScoreScale`, `ScoreScaleSetting` |
| Календарь | `CalendarEvent`, `CalendarEventOverride`, `CalendarHomework` |

Полное описание полей, типов, FK и индексов — в [`data-model.md`](data-model.md).

### 7.3. Миграции

- Скрипты — `migrations/versions/`.
- Цепочка линейная, один head.
- На `main` head — `a1b2c3d4e5f7` (цепочка: `… → c1d2e3f4a5b6 → c9d0e1f2a3b4 → d0e1f2a3b4c5 → a1b2c3d4e5f7`).
- На `tutor-cabinet-phase-1` head — `d1a2b3c4e5f6` (в `main` отсутствует).
- Контейнер `web` при старте выполняет `alembic upgrade head` (см. `Dockerfile` CMD).
- Новая миграция:

```bash
docker compose exec web alembic revision --autogenerate -m "description"
docker compose exec web alembic upgrade head
```

- Проверка цепочки:

```bash
docker compose exec web alembic heads
```

Важно: тестовая схема создаётся не Alembic, а `Base.metadata.create_all` (см. `tests/conftest.py`), поэтому миграции проверяются отдельным тестом `test_migrations.py`.

---

## 8. Аутентификация и авторизация

### 8.1. Вход и JWT

`app/api/auth.py`:

- `POST /api/v1/auth/login` принимает `OAuth2PasswordRequestForm`;
- проверяет блокировку логина/IP до обращения к БД;
- ищет пользователя, проверяет bcrypt-хеш в пуле потоков;
- выдаёт JWT с `sub = username` и `exp`;
- успешный вход сбрасывает счётчик логина;
- пишет события `login_success`, `login_failure`, `login_locked`, `login_blocked`.

`app/api/deps.py`:

```python
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")

async def get_current_user(token=Depends(oauth2_scheme), session=Depends(get_db)) -> User:
    payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    username = payload.get("sub")
    user = await session.scalar(
        select(User).options(selectinload(User.roles)).where(User.username == username)
    )
    if user is None or not user.is_active:
        raise HTTPException(status_code=403, detail="Пользователь не найден или заблокирован")
    return user
```

Особенности:

- роль загружается через `selectinload`, чтобы не было ленивой загрузки в async-контексте;
- заблокированный пользователь получает `403`;
- неверный/просроченный токен — `401`.

### 8.2. Проверка роли

```python
def require_role(required_role: str):
    async def role_dependency(current_user: User = Depends(get_current_user)) -> User:
        roles = [role.name for role in current_user.roles]
        if required_role not in roles and "admin" not in roles:
            raise HTTPException(status_code=403, detail=f"Недостаточно прав. Требуется роль: {required_role}")
        return current_user
    return role_dependency
```

`require_role("teacher")` пропускает и преподавателя, и администратора. Именно так защищены почти все управляющие эндпоинты.

### 8.3. Правила доступа (`app/api/access.py`)

Модуль не является роутером — это набор функций, которые вызываются внутри эндпоинтов.

| Функция | Что проверяет |
|---------|---------------|
| `is_admin(user)` | Есть ли роль `admin` |
| `teacher_subject_codes(session, user)` | Коды предметов: админу — все активные, учителю — назначенные |
| `has_subject(session, user, code)` | Доступен ли предмет |
| `can_access_variant(session, user, template)` | Админ — любой; учитель — публичный или свой; ученик — если есть попытка |
| `can_access_student(session, user, student_id)` | Админ — любой; сам ученик; создатель; участник группы учителя |
| `can_manage_stimulus(user, stimulus)` | Автор стимула или админ |
| `can_manage_task(session, user, task)` | Автор задания с доступом к предмету или админ |
| `can_edit_task(session, user, task)` | Правка задания: автор, админ или учитель предмета для задания ФИПИ |

Ключевое правило `can_access_student`:

```
admin → True
current_user.id == student_id → True
User.created_by_id == current_user.id → True
ученик состоит в группе, где Group.teacher_id == current_user.id → True
иначе → False
```

Это защита от IDOR: знание UUID чужого ученика не даёт доступа.

### 8.4. Защита от перебора паролей

`app/core/login_throttle.py`:

- `login_throttle` — по логину: 5 неудач за 300 с → блокировка 300 с;
- `ip_throttle` — по IP: 20 неудач за 300 с → блокировка 300 с (в продакшн-стеке `LOGIN_IP_MAX_ATTEMPTS` по умолчанию 200, чтобы за одним NAT не блокировалась вся школа; в коде/dev — 20);
- состояние в памяти процесса, не переживает перезапуск;
- при нескольких воркерах лимиты не общие — известное ограничение;
- `client_key(request)` учитывает `X-Forwarded-For` (nginx перезаписывает заголовок).

### 8.5. Хеширование паролей

`app/core/security.py`:

- bcrypt — CPU-bound (≈0.25 с на хеш), поэтому вызовы вынесены в отдельный `ThreadPoolExecutor`;
- число потоков: `max(2, min(4, os.cpu_count()))`;
- синхронные `verify_password` / `get_password_hash` остаются для скриптов и тестов;
- асинхронные обёртки `verify_password_async` / `get_password_hash_async` используются в API;
- `generate_password` использует `secrets`, гарантирует символ из каждого выбранного набора.

---

## 9. API-слой

### 9.1. Каталог роутеров

| Роутер | Префикс | Тег | Назначение | Основной доступ |
|--------|---------|-----|------------|-----------------|
| `auth` | `/api/v1/auth` | Auth | Вход, профиль, смена пароля | Все / авторизованные |
| `users` | `/api/v1/users` | Users | Пользователи, массовое создание, предметы | teacher/admin |
| `student_profiles` | `/api/v1` | Student profiles | Источники и профиль ученика | teacher/admin |
| `groups` | `/api/v1/groups` | Groups | Группы и инвайт-коды | Авторизованные / teacher |
| `assignments` | `/api/v1/assignments` | Assignments | Назначения | teacher/admin |
| `attempts` | `/api/v1/attempts` | Attempts & Solving | Прохождение и разбор | Авторизованные |
| `answer_attachments` | `/api/v1/attempts` | Attempts & Solving | Вложения сдачи ученика | Владелец попытки / staff с доступом |
| `analytics` | `/api/v1/analytics` | Analytics | Аналитика | teacher/admin, ученик — себя |
| `analytics_mastery` | `/api/v1/analytics` | Analytics | Успешность по номерам (mastery) | teacher/admin |
| `tasks` | `/api/v1/tasks` | Tasks / Import | Импорт КИМ, варианты, вложения | teacher/admin |
| `constructor` | `/api/v1/tasks` | Constructor | Сборка вариантов | teacher/admin |
| `knowledge` | `/api/v1/knowledge` | Knowledge Base | База знаний | teacher/admin |
| `subjects` | `/api/v1/subjects` | Subjects | Предметы и профили | Авторизованные / admin |
| `stimuli` | `/api/v1/stimuli` | Stimuli | Общие условия | teacher/admin |
| `media` | `/api/v1/media` | Media | Медиа | teacher/admin / по доступу |
| `files` | `/api/v1/files` | Files | Файлы заданий, архив | Смешанный: архив — по доступу к варианту, файл — по UUID |
| `rubrics` | `/api/v1/tasks` | Rubrics | Рубрики заданий | teacher/admin |
| `reviews` | `/api/v1/reviews` | Reviews | Ручная проверка Части 2 | teacher/admin |
| `score_scales` | `/api/v1/score-scales` | Score scales | Шкалы перевода | teacher/admin |
| `notifications` | `/api/v1/notifications` | Notifications | Лента уведомлений | Авторизованные |
| `calendar` | `/api/v1/calendar` | Calendar | Календарь | teacher/admin / участники |

Несколько роутеров делят префикс: `tasks`, `constructor`, `rubrics` — `/api/v1/tasks`; `analytics`, `analytics_mastery` — `/api/v1/analytics`. FastAPI объединяет их по путям, конфликтов нет.

### 9.2. Полный перечень эндпоинтов

#### Auth

| Метод | Путь | Доступ |
|-------|------|--------|
| POST | `/api/v1/auth/login` | Все |
| GET | `/api/v1/auth/me` | Авторизованные |
| POST | `/api/v1/auth/change-password` | Авторизованные |

#### Users

| Метод | Путь | Доступ |
|-------|------|--------|
| GET | `/api/v1/users/` | teacher/admin |
| GET | `/api/v1/users/credentials` | teacher/admin |
| GET | `/api/v1/users/{user_id}` | teacher/admin |
| POST | `/api/v1/users/` | teacher/admin |
| POST | `/api/v1/users/bulk` | teacher/admin |
| PATCH | `/api/v1/users/{user_id}` | teacher/admin |
| DELETE | `/api/v1/users/{user_id}` | teacher/admin |
| GET | `/api/v1/users/{user_id}/subjects` | admin |
| PUT | `/api/v1/users/{user_id}/subjects` | admin |

#### Student profiles

| Метод | Путь | Доступ |
|-------|------|--------|
| GET | `/api/v1/student-sources` | teacher/admin |
| POST | `/api/v1/student-sources` | teacher/admin |
| GET | `/api/v1/users/{user_id}/profile` | Создатель / admin |
| PUT | `/api/v1/users/{user_id}/profile` | Создатель / admin |

#### Groups

| Метод | Путь | Доступ |
|-------|------|--------|
| POST | `/api/v1/groups/` | teacher/admin |
| POST | `/api/v1/groups/join` | Авторизованные |
| GET | `/api/v1/groups/` | Авторизованные (свои) |
| GET | `/api/v1/groups/{group_id}` | Владелец / admin |
| POST | `/api/v1/groups/{group_id}/students` | teacher/admin |
| DELETE | `/api/v1/groups/{group_id}/students/{student_id}` | teacher/admin |
| PATCH | `/api/v1/groups/{group_id}` | teacher/admin |
| DELETE | `/api/v1/groups/{group_id}` | teacher/admin |

#### Assignments

| Метод | Путь | Доступ |
|-------|------|--------|
| POST | `/api/v1/assignments/` | teacher/admin |
| POST | `/api/v1/assignments/bulk` | teacher/admin |
| GET | `/api/v1/assignments/` | Авторизованные (свои) |
| GET | `/api/v1/assignments/{assignment_id}` | Участники |
| PATCH | `/api/v1/assignments/{assignment_id}` | Автор / admin |
| DELETE | `/api/v1/assignments/{assignment_id}` | Автор / admin |

#### Attempts

| Метод | Путь | Доступ |
|-------|------|--------|
| POST | `/api/v1/attempts/start` | Авторизованные |
| POST | `/api/v1/attempts/{attempt_id}/submit` | Владелец попытки |
| PUT | `/api/v1/attempts/{attempt_id}/answers` | Владелец попытки |
| POST | `/api/v1/attempts/{attempt_id}/check` | Владелец попытки |
| POST | `/api/v1/attempts/{attempt_id}/answers/{task_id}/attachments` | Владелец попытки |
| DELETE | `/api/v1/attempts/{attempt_id}/answers/{task_id}/attachments/{attachment_id}` | Владелец попытки |
| GET | `/api/v1/attempts/` | Авторизованные (свои) |
| GET | `/api/v1/attempts/{attempt_id}` | Владелец после сдачи / teacher / admin |

#### Analytics

| Метод | Путь | Доступ |
|-------|------|--------|
| GET | `/api/v1/analytics/criteria` | teacher/admin |
| GET | `/api/v1/analytics/criteria/reasons` | teacher/admin |
| GET | `/api/v1/analytics/students` | teacher/admin |
| GET | `/api/v1/analytics/students/{student_id}` | teacher/admin / ученик — себя |
| GET | `/api/v1/analytics/students/{student_id}/tasks` | teacher/admin |
| GET | `/api/v1/analytics/students/{student_id}/criteria` | teacher/admin |
| GET | `/api/v1/analytics/assignments/{assignment_id}` | teacher/admin |
| GET | `/api/v1/analytics/variants/{test_template_id}` | teacher/admin |
| GET | `/api/v1/analytics/groups/{group_id}/tasks-stats` | teacher/admin |
| GET | `/api/v1/analytics/attempts/{attempt_id}/details` | teacher/admin |
| GET | `/api/v1/analytics/task-mastery` | teacher/admin |

#### Tasks / Import

| Метод | Путь | Доступ |
|-------|------|--------|
| POST | `/api/v1/tasks/import/{kim_number}` | teacher/admin + предмет |
| GET | `/api/v1/tasks/variants` | teacher/admin |
| GET | `/api/v1/tasks/variants/{variant_id}` | Автор / публичный / admin |
| PATCH | `/api/v1/tasks/variants/{variant_id}` | Автор / admin |
| DELETE | `/api/v1/tasks/variants/{variant_id}` | Автор / admin |
| PATCH | `/api/v1/tasks/{task_id}` | Автор с доступом к предмету; ФИПИ — учитель предмета; admin |
| POST | `/api/v1/tasks/{task_id}/files` | Автор задания / admin |
| DELETE | `/api/v1/tasks/{task_id}/files/{file_id}` | Автор задания / admin |

#### Constructor

| Метод | Путь | Доступ |
|-------|------|--------|
| POST | `/api/v1/tasks/variants` | teacher/admin |
| POST | `/api/v1/tasks/variants/{variant_id}/tasks` | Автор варианта |
| DELETE | `/api/v1/tasks/variants/{variant_id}/tasks/{task_id}` | Автор варианта |
| POST | `/api/v1/tasks/variants/{variant_id}/reorder` | Автор варианта |
| GET | `/api/v1/tasks/variants/{variant_id}/export` | Автор / публичный / admin |
| POST | `/api/v1/tasks/variants/import-json` | teacher/admin |
| POST | `/api/v1/tasks/variants/import-fipi` | teacher/admin |
| POST | `/api/v1/tasks/variants/{variant_id}/publish` | Автор варианта / admin |
| POST | `/api/v1/tasks/variants/{variant_id}/duplicate` | Автор / admin |
| POST | `/api/v1/tasks/variants/{variant_id}/tasks/{task_id}/duplicate` | Автор варианта |

#### Knowledge Base

| Метод | Путь | Доступ |
|-------|------|--------|
| GET | `/api/v1/knowledge/tasks` | teacher/admin + предмет |
| POST | `/api/v1/knowledge/tasks` | teacher/admin + предмет |
| GET | `/api/v1/knowledge/tasks/{task_id}` | teacher/admin + предмет |
| PATCH | `/api/v1/knowledge/tasks/{task_id}` | Автор задания / admin |
| DELETE | `/api/v1/knowledge/tasks/{task_id}` | Автор задания / admin |
| POST | `/api/v1/knowledge/variants/from-tasks` | teacher/admin |
| POST | `/api/v1/knowledge/variants/{variant_id}/tasks/bulk` | Автор варианта |
| GET | `/api/v1/knowledge/fipi/options` | teacher/admin |
| POST | `/api/v1/knowledge/fipi/import` | teacher/admin |
| POST | `/api/v1/knowledge/kompege-task/import` | teacher/admin |

#### Subjects / Stimuli / Rubrics

| Метод | Путь | Доступ |
|-------|------|--------|
| GET | `/api/v1/subjects` | Авторизованные (свои) |
| POST | `/api/v1/subjects` | admin |
| GET | `/api/v1/subjects/{code}/profile` | Авторизованные |
| PUT | `/api/v1/subjects/{code}/tasks/{exam_number}` | admin |
| DELETE | `/api/v1/subjects/{code}/tasks/{exam_number}` | admin |
| POST | `/api/v1/stimuli` | teacher/admin |
| GET | `/api/v1/stimuli` | teacher/admin |
| GET | `/api/v1/stimuli/{stimulus_id}` | Авторизованные с доступом |
| PATCH | `/api/v1/stimuli/{stimulus_id}` | Автор / admin |
| DELETE | `/api/v1/stimuli/{stimulus_id}` | Автор / admin |
| GET | `/api/v1/tasks/{task_id}/rubric` | teacher/admin |
| PUT | `/api/v1/tasks/{task_id}/rubric` | teacher/admin |

#### Reviews

| Метод | Путь | Доступ |
|-------|------|--------|
| GET | `/api/v1/reviews/queue` | teacher/admin |
| GET | `/api/v1/reviews/{answer_id}` | teacher/admin |
| PUT | `/api/v1/reviews/{answer_id}` | teacher/admin |
| POST | `/api/v1/reviews/{answer_id}/complete` | teacher/admin |
| POST | `/api/v1/reviews/{answer_id}/reopen` | teacher/admin |
| POST | `/api/v1/reviews/{answer_id}/annotations` | teacher/admin |
| PATCH | `/api/v1/reviews/{answer_id}/annotations/{annotation_id}` | teacher/admin |
| DELETE | `/api/v1/reviews/{answer_id}/annotations/{annotation_id}` | teacher/admin |

#### Score scales / Calendar / Media / Files

| Метод | Путь | Доступ |
|-------|------|--------|
| GET | `/api/v1/score-scales` | teacher/admin |
| PUT | `/api/v1/score-scales` | teacher/admin |
| GET | `/api/v1/score-scales/convert` | teacher/admin |
| GET | `/api/v1/calendar` | Авторизованные |
| POST | `/api/v1/calendar/events` | teacher/admin |
| PATCH | `/api/v1/calendar/events/{event_id}` | Автор / admin |
| DELETE | `/api/v1/calendar/events/{event_id}` | Автор / admin |
| POST | `/api/v1/calendar/events/{event_id}/homework` | Автор события / admin |
| PATCH | `/api/v1/calendar/homework/{homework_id}` | Автор события / admin |
| DELETE | `/api/v1/calendar/homework/{homework_id}` | Автор события / admin |
| POST | `/api/v1/media` | teacher/admin |
| GET | `/api/v1/media/{media_id}` | Автор/админ, доступ к варианту или ученик с попыткой по заданию |
| DELETE | `/api/v1/media/{media_id}` | Автор / admin |
| GET | `/api/v1/files/variant/{template_id}/archive` | Админ / автор или публичный вариант / ученик с попыткой |
| GET | `/api/v1/files/{file_id}` | Без авторизации (непредсказуемый UUID; нужен для `<img src>`) |

#### Notifications

| Метод | Путь | Доступ |
|-------|------|--------|
| GET | `/api/v1/notifications` | Авторизованные (свои) |
| POST | `/api/v1/notifications/{notification_id}/read` | Владелец уведомления |
| POST | `/api/v1/notifications/read-all` | Авторизованные (свои) |

> Некоторые роутеры (`media`, `stimuli`, `subjects`, `score_scales`) дублируют пути с завершающим слэшем и без него; дубли скрыты из OpenAPI (`include_in_schema=False`) для совместимости клиентов.

### 9.3. Соглашения по ответам

- Успешное создание — `201`.
- Удаление — `204`.
- Ошибки валидации — `422` (FastAPI/Pydantic).
- Нарушение прав — `403`.
- Не найдено — `404`.
- Конфликт состояния (попытка завершена, лимит попыток) — `400`.
- БД занята/таймаут — `503` + `Retry-After`.

---

## 10. Валидация и схемы

### 10.1. Pydantic-схемы

Схемы лежат в `app/schemas/` и в самих роутерах (локальные `BaseModel`).

| Файл | Содержимое |
|------|------------|
| `answer_spec.py` | `MatchingSpec`, `GapTableSpec`, `SequenceOrderSpec`, `MultiSelectSpec`, `ShortTextSpec`, `ExtendedSpec`, `validate_task_config` |
| `user.py` | `UserCreate`, `UserUpdate`, `Token`, `UserResponse`, `PasswordPolicy`, `SubjectResponse` |
| `student_profile.py` | `StudentProfileUpdate`, `StudentSourceCreate/Response` |
| `submission.py` | `submission_config`: секции `comment`/`files`/`code`, `review_policy`, нормализация |
| `notification.py` | Уведомление: элементы ленты и счётчик непрочитанных |
| `review.py` | Очередь, детали, сохранение, аннотации |
| `rubric.py` | Рубрика и критерии |
| `score_scale.py` | Шкала, строки, конвертация |

### 10.2. Валидация задания

`validate_task_config(*, answer_type, answer_spec, scoring_config, key)`:

1. Проверяет `answer_spec` по схеме выбранного типа.
2. Проверяет `scoring_config`: стратегия задана и есть в реестре.
3. Для типов с автопроверкой требует непустой `key`.

Особенности:

- `answer_spec = None` допустим для большинства типов (разметка заполняется по мере ввода);
- для `extended` разметка обязательна: без подполей невозможно проверить ответ;
- `extra="forbid"` — неизвестные поля в разметке отклоняются;
- сообщения об ошибках показываются преподавателю в конструкторе.

### 10.3. Валидация назначения и календаря

`AssignmentCreate` / `AssignmentBulkCreate`:

- ровно одна цель (`group_id` XOR `student_id`) для одиночного;
- хотя бы одна цель для массового;
- `start_time < deadline`;
- `start_time < soft_deadline < deadline`;
- `duration_minutes` (если задана) — от 1 до 10080 минут.

`CalendarEventCreate`:

- ровно одна цель;
- `ends_at > starts_at`;
- цвет из фиксированного набора;
- ссылка начинается с `http://` или `https://`;
- корректное повторение.

---

## 11. Доменные сервисы

### 11.1. Оценивание (`app/core/grading.py`)

Модуль не зависит от БД и легко тестируется.

#### Легаси-путь информатики

- `normalize(value)` — нижний регистр, экранированные `\n`/`\r`/`\t` → пробел, любые пробелы → один пробел, trim.
- `is_two_point_task(number, key)` — номер 26/27 и ключ из двух значений.
- `task_max_points(number, key)` — 2 для двухбалльных, иначе 1.
- `grade_answer(number, key, user_answer)`:
  - два значения: совпало 2 → `correct`/2, совпало 1 → `partial`/1, иначе `incorrect`/0;
  - обычное: точное совпадение после нормализации → `correct`/1.

#### Реестр стратегий

Стратегии регистрируются декоратором `@register_strategy(name)`:

| Стратегия | Поведение | Параметры |
|-----------|-----------|-----------|
| `exact` | Полное совпадение; варианты через `;` в ключе | `accepted`, `mode`, `ignore_spaces` |
| `positional` | Сравнение позиция в позицию | `errors_to_score` |
| `set` | Сравнение множеств | `partial_score`, `substitution_partial` |
| `per_value` | Несколько значений без учёта порядка | `values`, `partial_score` |

`grade_task_answer(number, key, user_answer, max_score, scoring_config)`:

- если `scoring_config.strategy` задана — вызывает стратегию;
- иначе — легаси-путь;
- `scoring_config` — JSONB вида `{"strategy": "positional", "errors_to_score": {"1": 1, "2": 0}}`.

Статусы: `correct`, `partial`, `incorrect`, `на_проверке`.

#### Развёрнутый ответ

`attempt_finalizer._is_manual_review(task)` определяет, что ответ требует ручной проверки. Ручная проверка зависит от части задания: Часть 2 получает `на_проверке` и 0 баллов до проверки, а Часть 1 всегда оценивается автоматически (файлы/код/комментарий не блокируют балл).

### 11.2. Закрытие просроченных попыток (`app/services/attempt_finalizer.py`)

`finalize_expired_attempts(session, assignment_ids=None, student_ids=None, limit=None)`:

- ищет незавершённые попытки, у которых истёк `deadline` **или** `started_at + duration_minutes` (если длительность задана);
- удаляет пустые ответы (учитываются `user_answer`, `payload`, `comment`, `code` и вложения — `answer_has_content`);
- проверяет сохранённые ответы;
- ставит `finished_at = min(deadline, started_at + duration_minutes)` (а не текущее время; если длительность не задана — `deadline`);
- обрабатывает не более `limit` (по умолчанию 50) за вызов;
- пишет событие `attempt_auto_submitted`.

Используется:

- фоновым монитором;
- стартом попытки (перед проверкой дедлайна);
- разбором попытки;
- аналитикой.

### 11.3. Импорт КИМ (`app/services/kege_importer.py`)

`import_kim_to_db(kim_number, session, author_id, force_refresh, title, is_public)`:

1. Ищет вариант по `external_kim` **до** сетевого запроса.
2. Если найден и `force_refresh=False` — возвращает существующий.
3. Загружает `https://kompege.ru/api/v1/variant/kim/{kim_number}`.
4. Нормализует задания.
5. Создаёт или обновляет `Task` по паре `(external_task_id, number)`.
6. Выдаёт `kb_number` только новым заданиям.
7. Создаёт/пересобирает `TestTemplate` и `TestTemplateTask`.
8. Для троек 19/20/21 создаёт `Stimulus` с общим условием.
9. Сохраняет файлы как `TaskFile` (внешние ссылки).

Особенности:

- предмет всегда `informatics`, источник `kompege`;
- `title`: явное название → `description` с kompege → `«Вариант КИМ №…»`;
- `is_public` применяется только при создании;
- `force_refresh` пересобирает состав варианта, не трогая банк заданий;
- ошибки — `KEGEImportError`.

### 11.4. Файлы и кэш (`app/services/file_service.py`)

- Один общий `httpx.AsyncClient` на процесс (timeout 30 с, до 32 соединений).
- `fetch_remote_file(relative_url)`:
  - проверяет кэш по SHA-256 от URL;
  - если файл свежий (TTL 7 дней) — читает с диска;
  - иначе скачивает, атомарно пишет в кэш.
- `fetch_task_file_content(task_file)`:
  - если `media_asset_id` — читает из локального хранилища;
  - иначе — из кэша/kompege.
- `build_variant_archive(template_id)` — ZIP всех файлов варианта с уникальными именами.
- `prune_remote_cache()` — удаляет устаревшие файлы при старте.

Кэш лежит в `MEDIA_ROOT/remote-cache/<2 hex>/<hash>`.

### 11.5. Медиа (`app/services/media_service.py`)

- `validate_upload(filename, content_type, size)`:
  - не пустой;
  - не больше `MEDIA_MAX_BYTES`;
  - MIME в белом списке;
  - расширение в белом списке.
- `store_media(...)` (async):
  - имя объекта — UUID + расширение (защита от коллизий и path traversal);
  - исходное имя — только в БД;
  - бэкенд выбирается `MEDIA_STORAGE_BACKEND`: `local` — том `MEDIA_ROOT`,
    `s3` — S3-совместимое хранилище (Beget);
  - для S3 ключ объекта — `S3_PREFIX/<uuid>.<ext>`, в `storage_path` хранится
    полный ключ, в `storage_backend` — `s3`;
  - возвращает `MediaAsset` (не добавляет в сессию).
- `read_media(asset)` / `delete_media_file(asset)` (async) — читают и удаляют
  файл тем бэкендом, которым он был сохранён (`asset.storage_backend`), поэтому
  старые локальные файлы остаются доступными после переключения на S3.
- Сетевые вызовы S3 выполняются через `anyio.to_thread` с кэшированным
  boto3-клиентом; отсутствующий объект (`NoSuchKey`/404) превращается в
  `FileNotFoundError`.
- Подробности настройки — `docs/media-storage.md`.

Активное содержимое (`image/svg+xml`) отдаётся как `attachment`, остальные — `inline`.

### 11.6. Нумерация (`app/services/numbering.py`)

- `next_task_kb_number(session, subject)` — `max(kb_number) + 1` по предмету.
- `next_stimulus_kb_number(session, subject)` — аналогично для стимулов.
- Уникальный индекс `(kb_number, subject)` защищает от коллизий.
- При конкурентном создании возможна коллизия — это осознанное упрощение.

### 11.7. Профили предметов (`app/subjects/`)

- `SubjectProfile` — dataclass с кодом, названием, частями, максимумами, `TaskSpec`.
- `TaskSpec` — номер, часть, максимум, допустимые типы ответа, метка группы.
- `register_profile` / `get_profile` / `build_profile` / `reset_profiles`.
- Встроенные профили: `informatics`, `history`, `social_studies`.
- `load_profiles_from_db(session)` накладывает на встроенные профили:
  - предметы, созданные администратором (`subject_profiles`);
  - переопределения максимумов (`subject_task_settings`).
- Ядро не ветвится по коду предмета: различия вынесены в профили и реестры.

---

## 12. Ключевые сценарии в коде

### 12.1. Импорт варианта

```
POST /api/v1/tasks/import/{kim_number}
  → require_role("teacher")
  → has_subject("informatics")
  → import_kim_to_db()
      → fetch_kim_variant()
      → normalize_kim_tasks()
      → upsert Task + TaskFile
      → create/rebuild TestTemplate + TestTemplateTask
      → create Stimulus для 19/20/21
  → log_event("kim_imported")
```

### 12.2. Старт попытки

```
POST /api/v1/attempts/start
  → загрузка Assignment
  → проверка цели (ученик/группа)
  → проверка start_time
  → finalize_expired_attempts(assignment, student)
  → проверка deadline
  → загрузка задач варианта
  → advisory_xact_lock("kege:attempt-start", assignment:student)
  → поиск незавершённой попытки
  → если нет: проверка max_attempts, создание TestAttempt
  → если trainer: копирование ответов предыдущей попытки как incorrect
  → загрузка сохранённых ответов
  → ответ без правильных ключей
  → log_event("attempt_started" / "attempt_resumed")
```

### 12.3. Сохранение черновика

```
PUT /api/v1/attempts/{id}/answers
  → _load_attempt(for_share=True)
  → проверка владельца
  → если попытка завершена:
      → разрешено только при allow_resubmit_part2
      → только Часть 2
      → удаление старой Review
  → upsert StudentAnswer
  → commit
  → при resubmit: пересчёт score
```

### 12.4. Сдача попытки

```
POST /api/v1/attempts/{id}/submit
  → _load_attempt()
  → проверка владельца
  → если уже завершена: идемпотентный ответ
  → _load_attempt(for_update=True)
  → повторная проверка finished_at
  → обработка ответов (создание/обновление/удаление пустых)
  → _apply_answer() для каждого
  → score = сумма баллов
  → finished_at = now
  → commit
  → _submit_result_payload()
  → log_event("attempt_submitted")
```

### 12.5. Проверка одного задания в тренажёре

```
POST /api/v1/attempts/{id}/check
  → проверка владельца
  → запрет для завершённой попытки
  → проверка mode == trainer
  → grade_task_answer()
  → upsert StudentAnswer
  → log_event("answer_checked")
```

### 12.6. Ручная проверка Части 2

```
GET  /api/v1/reviews/queue          → очередь на_проверке
GET  /api/v1/reviews/{answer_id}    → экран проверки
PUT  /api/v1/reviews/{answer_id}    → черновик
POST /api/v1/reviews/{answer_id}/complete → завершение
POST /api/v1/reviews/{answer_id}/reopen   → переоткрытие
POST/PATCH/DELETE .../annotations   → журнал замечаний
```

Доступ: `can_access_student` + `has_subject`; администратор — любая работа.

### 12.7. Аналитика

```
GET /api/v1/analytics/assignments/{id}
  → require_role("teacher")
  → проверка автора назначения или admin
  → матрица учеников × задания
  → test_score по шкале
```

```
GET /api/v1/analytics/students/{id}
  → ученик — только себя
  → иначе can_access_student()
```

---

## 13. Фоновые задачи и конкурентность

| Механизм | Где | Назначение |
|----------|-----|------------|
| Advisory lock `KEGE_ATT` | `main._monitor_expired_attempts` | Один монитор на все воркеры |
| Advisory xact lock `kege:attempt-start` | `attempts.start_test_attempt` | Защита от двух незавершённых попыток |
| Advisory xact lock `kege:attempt-score` | `attempts` (сдача/проверка) | Сериализация пересчёта итогового балла |
| `FOR UPDATE` / `FOR SHARE` | `attempts` | Согласованность сдачи и сохранения |
| Пачки по 50 | `attempt_finalizer` | Не держать блокировки сотен строк |
| `lock_timeout=5s` | `database.py` | Не зависать на блокировке |
| `statement_timeout=120s` | `database.py` | Ограничить тяжёлый запрос |
| `idle_in_transaction_session_timeout=60s` | `database.py` | Закрыть забытую транзакцию |
| Пул bcrypt 2–4 потока | `security.py` | Не блокировать event loop |
| Общий `httpx.AsyncClient` | `file_service.py` | Переиспользовать соединения |
| In-memory throttle | `login_throttle.py` | Быстрая защита от перебора |

Известные ограничения:

- throttle не общий между воркерами;
- нумерация `kb_number` теоретически может дать коллизию при конкурентном создании (защищена уникальным индексом);
- монитор запускается в каждом воркере, но работает один.

---

## 14. Логирование, мониторинг и бизнес-события

### 14.1. JSON-логи

`app/core/logging.py` — `JsonFormatter`:

```json
{"ts": "2026-10-13T12:00:00.000000+00:00", "level": "info",
 "logger": "uvicorn.access", "message": "..."}
```

- конфиг — `app/core/logging_config.json`;
- подключается через `uvicorn --log-config`;
- uvicorn и приложение пишут одинаковый формат;
- Alloy читает JSON, Loki хранит, Grafana строит панели.

### 14.2. Бизнес-события

`app/core/business_log.py`:

```python
log_event("attempt_submitted", "попытка сдана", score=..., max_score=...)
```

- `event` — машиночитаемое поле;
- остальные ключи попадают в JSON;
- уровень: `INFO` — действие, `WARNING` — отказ, `ERROR` — сбой.

Полный каталог событий — в [`business-events.md`](business-events.md); сводка — в [`business-domain.md`](business-domain.md), раздел 11.2. Ключевые:

- вход/пароль: `login_success`, `login_failure`, `login_locked`, `login_blocked`, `password_changed`;
- попытки: `attempt_started`, `attempt_resumed`, `attempt_submitted`, `attempt_auto_submitted`, `answer_checked`;
- импорт/варианты: `kim_imported`, `kim_import_failed`, `variant_created`, `variant_published`, `variant_duplicated`, `variant_imported_json`, `fipi_variant_imported`;
- база знаний: `knowledge_task_created/updated/deleted`, `variant_created_from_kb`, `variant_tasks_added_from_kb`, `fipi_knowledge_imported`;
- проверка: `review_started/completed/reopened`, `annotation_added`;
- медиа/файлы: `media_uploaded`, `media_rejected`, `file_fetch_failed`, `file_archive_failed`;
- прочее: `rubric_saved`, `score_scale_updated`, `stimulus_created/deleted`, `student_profile_updated`, `subject_created`, `teacher_subjects_changed`.

### 14.3. Health и метрики

- `GET /health` — проверка БД.
- Grafana-панели в `monitoring/grafana/dashboards/` (валидируются в CI).
- Alloy-конфиг в `monitoring/alloy/config.alloy`.

---

## 15. Обработка ошибок

### 15.1. HTTP-ошибки

- `HTTPException` с понятным русским сообщением.
- `401` — неверный/просроченный токен.
- `403` — нет прав, заблокирован, чужой объект.
- `404` — объект не найден.
- `400` — нарушение состояния (попытка завершена, лимит, время).
- `422` — валидация Pydantic/профиля.
- `503` — БД занята/таймаут.

### 15.2. Ошибки БД

В `main.create_app` зарегистрирован обработчик `DBAPIError`:

| Ошибка asyncpg | Ответ |
|----------------|-------|
| `LockNotAvailableError`, `DeadlockDetectedError` | `503` + `Retry-After: 1` |
| `QueryCanceledError` (statement_timeout) | `503` + `Retry-After: 2` |
| Прочее | `500` + «Ошибка базы данных» |

Это превращает потенциально бесконечное ожидание в понятную временную ошибку.

### 15.3. Внешние ошибки

- `KEGEImportError` — импорт не удался.
- `FileFetchError` — файл не скачан.
- `MediaValidationError` — файл не прошёл проверку.
- Ошибки логируются, клиент получает понятное сообщение.

---

## 16. Тестирование

### 16.1. Конфигурация

`pytest.ini`:

```ini
[pytest]
asyncio_mode = auto
asyncio_default_fixture_loop_scope = function
testpaths = tests
```

### 16.2. Фикстуры (`tests/conftest.py`)

- Переменные окружения задаются **до** импорта приложения.
- Тестовая БД — `kege_test` (создаётся при необходимости).
- Перед каждым тестом: `drop_all` + `create_all` + роли + предметы.
- `reset_profiles()` — сброс реестра профилей.
- `reset_login_throttle()` — сброс счётчиков.
- `client` — `httpx.AsyncClient` с `ASGITransport` (без сети).
- `make_user` — создание пользователя с ролью; учителю сразу выдаётся информатика.
- `auth_headers` — логин через API и заголовок `Authorization`.
- `admin_headers`, `teacher_headers`, `teacher2_headers`, `student_headers`.
- `seeded_variant` — мок `fetch_kim_variant` + импорт варианта.
- `enrolled_assignment` — группа → назначение → ученик вступил.
- На Windows включается `WindowsSelectorEventLoopPolicy` (asyncpg несовместим с Proactor).

### 16.3. Покрытие

46 файлов (плюс `conftest.py`):

| Область | Файлы |
|---------|-------|
| Аутентификация и доступ | `test_auth.py`, `test_login_throttle.py`, `test_credentials.py`, `test_users.py`, `test_management.py`, `test_create_superuser.py` |
| Профили учеников | `test_student_profiles.py` |
| Группы | `test_groups.py` |
| Назначения | `test_assignments.py`, `test_assignment_settings.py` |
| Попытки | `test_attempts.py`, `test_attempts_concurrency.py`, `test_trainer_mode.py`, `test_resubmit_part2.py`, `test_simulation_mode.py` |
| Оценивание | `test_grading.py`, `test_grading_strategies.py`, `test_extended_answers.py` |
| Доп. каналы сдачи | `test_submission_config.py`, `test_answer_attachments.py` |
| Проверка Части 2 и рубрики | `test_reviews.py`, `test_rubrics.py` |
| Аналитика | `test_analytics.py`, `test_analytics_criteria.py`, `test_test_score.py`, `test_mastery.py`, `test_analytics_mastery.py` |
| Варианты/задания/база знаний | `test_constructor.py`, `test_tasks.py`, `test_knowledge.py` |
| Предметы | `test_subjects_isolation.py`, `test_subject_profiles.py`, `test_subject_profiles_api.py`, `test_profile_plugin.py` |
| Медиа/файлы | `test_media.py`, `test_media_s3.py` |
| Шкалы | `test_score_scales.py` |
| Календарь | `test_calendar_events.py` |
| Импорт ФИПИ | `test_fipi_bank_api.py`, `test_fipi_import.py` |
| Инфраструктура | `test_health.py`, `test_docs.py`, `test_logging.py`, `test_business_log.py`, `test_stage2_events.py`, `test_migrations.py` |

Подробное описание фикстур и правил добавления тестов — [`testing.md`](testing.md).

### 16.4. Запуск

```bash
# Все тесты (backend в Docker)
docker compose exec -T web python -m pytest -q

# Один файл
docker compose exec -T web python -m pytest tests/test_attempts.py -q

# Один тест
docker compose exec -T web python -m pytest tests/test_attempts.py -k test_submit_attempt
```

Тесты используют отдельную БД, поэтому не трогают dev-данные. Сетевые вызовы к kompege.ru замоканы.

---

## 17. Как расширять систему

### 17.1. Добавить роутер

1. Создать `app/api/my_feature.py`.
2. Объявить `router = APIRouter(prefix="/api/v1/my-feature", tags=["My feature"])`.
3. Использовать `Depends(get_db)`, `Depends(get_current_user)` или `Depends(require_role("teacher"))`.
4. Импортировать и подключить в `app/main.py`:
   ```python
   from app.api.my_feature import router as my_feature_router
   ...
   app.include_router(my_feature_router)
   ```
5. Добавить тест в `tests/test_my_feature.py`.

### 17.2. Добавить модель и миграцию

1. Описать модель в `app/models/models.py`.
2. Создать миграцию:
   ```bash
   docker compose exec web alembic revision --autogenerate -m "add my table"
   ```
3. Проверить сгенерированный файл (autogenerate не всегда корректен).
4. Применить:
   ```bash
   docker compose exec web alembic upgrade head
   ```
5. Обновить `docs/data-model.md`.

### 17.3. Добавить предмет

1. Создать пакет `app/subjects/<code>/__init__.py` с `PROFILE`.
2. Импортировать и зарегистрировать в `app/subjects/__init__.py`.
3. Добавить предмет в миграцию/`seed` (справочник `subjects`).
4. Выдать доступ преподавателям через `user_subjects`.
5. Добавить тесты профиля.

### 17.4. Добавить тип ответа

1. Добавить схему в `app/schemas/answer_spec.py` и зарегистрировать в `ANSWER_SPEC_SCHEMAS`.
2. Добавить тип в `KEY_REQUIRED_TYPES`, если нужен ключ.
3. Создать Vue-компонент ввода (frontend).
4. Добавить стратегию проверки, если требуется.
5. Обновить `docs/answer-types.md`.
6. Добавить тесты.

### 17.5. Добавить стратегию проверки

1. В `app/core/grading.py`:
   ```python
   @register_strategy("my_strategy")
   def _grade_my_strategy(key, user_answer, *, max_score=1.0, config=None):
       ...
       return status, points
   ```
2. Стратегия автоматически появится в `strategy_names()` и в валидации.
3. Добавить тест в `test_grading_strategies.py`.

### 17.6. Добавить бизнес-событие

1. Вызвать `log_event("event_name", "описание", key=value, ...)`.
2. Добавить событие в документацию и, при необходимости, в Grafana-панель.
3. Добавить тест в `test_business_log.py` или `test_stage2_events.py`.

---

## 18. Производительность и надёжность

### 18.1. Что уже сделано

- Индексы под реальные запросы: попытки по назначению/ученику/дате, незавершённые попытки, дедлайны, файлы по `media_asset_id`.
- `selectinload` для ролей, файлов и стимулов — меньше N+1.
- Пачки по 50 при закрытии просроченных попыток.
- Advisory locks вместо блокировки всей таблицы.
- `lock_timeout` / `statement_timeout` / `idle_in_transaction_session_timeout`.
- Пул bcrypt-потоков.
- Кэш файлов kompege на 7 дней.
- Общий `httpx.AsyncClient`.
- Несколько воркеров uvicorn (`WEB_CONCURRENCY`, по умолчанию 2).
- `--proxy-headers` и `--forwarded-allow-ips` для корректного IP за nginx.
- `--timeout-keep-alive 65` согласован с nginx.

### 18.2. Узкие места

| Место | Риск | Что делать |
|-------|------|------------|
| Импорт КИМ | Много сетевых вызовов и записей | Импорт выполняется вручную, не в фоне; при необходимости — очередь |
| Аналитика | Тяжёлые агрегаты на больших данных | Индексы, пагинация, кэш (не реализовано) |
| `kb_number` | Коллизия при конкурентном создании | Уникальный индекс; при необходимости — sequence |
| Login throttle | Не общий между воркерами | Redis при масштабировании |
| Кэш файлов | Растёт на диске | TTL + `prune_remote_cache()` |
| Медиа | Диск может заполниться | Лимит 20 МБ, мониторинг тома |
| Долгие транзакции | Блокировки | Таймауты, короткие транзакции |

---

## 19. Безопасность

| Аспект | Реализация |
|--------|------------|
| Пароли | bcrypt, только хеш, показ один раз |
| JWT | `SECRET_KEY`, `HS256`, срок 24 ч |
| Роли | `require_role`, администратор проходит проверки |
| IDOR | `can_access_student`, `can_access_variant`, проверка владельца |
| Перебор | Логин/IP-троттлинг |
| Заблокированные | `is_active = false` → `403` |
| CORS | Белый список origin |
| OpenAPI в проде | `DOCS_ENABLED=false` |
| Медиа | Белый список MIME/расширений, лимит, UUID-имена |
| Path traversal | Имя на диске — UUID, исходное имя только в БД |
| Активное содержимое | SVG (`image/svg+xml`) отдаётся как `attachment` |
| Секреты | Через env, не в коде |
| Аудит | Бизнес-события в Loki |

---

## 20. Известные ограничения и технический долг

1. **Naive UTC.** В БД время без таймзоны (`datetime.utcnow`). Фронтенд конвертирует, но любой новый клиент обязан делать то же.
2. **Throttle в памяти.** Не работает между воркерами и не переживает перезапуск.
3. **Нет фоновой очереди.** Импорт КИМ и тяжёлая аналитика выполняются в HTTP-запросе.
4. **`kb_number` — счётчик.** При конкурентном создании возможна коллизия (защищена индексом).
5. **Дубли путей с/без слэша.** Скрыты из OpenAPI, но остаются в коде.
6. **Модели в одном файле.** `models.py` ~1130 строк; при росте стоит разнести по модулям.
7. **Нет версионирования заданий.** История изменений текста/ключа не хранится.
8. **Нет кэша аналитики.** Каждый запрос считает агрегаты заново.
9. **Нет rate limit на остальные эндпоинты.** Только на логин.
10. **Нет внешних уведомлений.** Уведомления только в приложении (`notifications`); push/email/Telegram не реализованы.
11. **Кабинет репетитора не в `main`.** Ветка `tutor-cabinet-phase-1` содержит API, схемы и миграцию, но не влита.
12. **Тесты не запускаются без PostgreSQL.** Нужен Docker/локальный PostgreSQL.
13. **`requirements.txt` без фиксации версий.** Воспроизводимость зависит от момента установки.
14. **`editor.md` и `llms*.txt`** — сторонние/служебные файлы, не проектная документация.

---

## 21. Связанные документы

| Документ | Что содержит |
|----------|--------------|
| [`business-domain.md`](business-domain.md) | Акторы, сущности, процессы, бизнес-правила, кабинет репетитора как следующий этап |
| [`data-model.md`](data-model.md) | Схема БД, поля, типы, FK, индексы, миграции |
| [`answer-types.md`](answer-types.md) | Типы ответов, `answer_spec`, `key`, `scoring_config`, стратегии |
| [`business-events.md`](business-events.md) | Каталог бизнес-событий и LogQL |
| [`frontend-architecture.md`](frontend-architecture.md) | Устройство frontend |
| [`testing.md`](testing.md) | Тесты backend и frontend, CI |
| [`documentation-index.md`](documentation-index.md) | Индекс документации и дорожная карта |
| [`../README.md`](../README.md) | Запуск, эндпоинты, роли, режимы, тесты |
| [`../DEPLOY.md`](../DEPLOY.md) | CI/CD и продакшн |
| [`../RUNBOOK.md`](../RUNBOOK.md) | Операции и типовые проблемы |
| [`../DEVOPS.md`](../DEVOPS.md) | Производительность и доступность |

---

*Документ актуален для `v0.20.0` (ветка `main`, head миграций `a1b2c3d4e5f7`). При расхождении документа и кода приоритет у кода.*
