# KEGE Platform

Платформа для проведения тренировочных вариантов ЕГЭ по информатике (КЕГЭ),
а также по истории и обществознанию. Импортирует варианты с
[kompege.ru](https://kompege.ru) и подборки из открытого банка ФИПИ, позволяет
учителям собирать собственные варианты, назначать их группам и ученикам, а
ученикам — проходить работы в тренажёре, проверочной или на станции КЕГЭ.

Стек: **FastAPI · SQLAlchemy 2 (async) · PostgreSQL 16 · Alembic · JWT**,
frontend — **Nuxt 4 + Nuxt UI v4** (SPA).

Текущий релиз — `v0.20.0` (ветка `main`, head миграций `a1b2c3d4e5f7`).

---

## Документация

Точка входа — [`docs/documentation-index.md`](docs/documentation-index.md):
каталог документов, дорожная карта и быстрый поиск по вопросам.

| Документ | Для кого | Что внутри |
|----------|----------|------------|
| [`docs/documentation-index.md`](docs/documentation-index.md) | Все | Индекс документации, дорожная карта, быстрый поиск |
| [`docs/business-domain.md`](docs/business-domain.md) | BA, SA, тестировщик | Акторы, сущности, процессы, бизнес-правила `BR-*`, состояния, права |
| [`docs/backend-architecture.md`](docs/backend-architecture.md) | SA, разработчик, тестировщик, девопс | Структура `app/`, запуск, конфигурация, БД, права, каталог эндпоинтов, сервисы, тесты |
| [`docs/frontend-architecture.md`](docs/frontend-architecture.md) | Разработчик | Структура `frontend/`, страницы, composables, редактор, темы, тесты |
| [`docs/data-model.md`](docs/data-model.md) | Все | Схема БД: таблицы, поля, FK, индексы, миграции |
| [`docs/api-overview.md`](docs/api-overview.md) | BA, SA, разработчик, тестировщик | Смысловая карта API по доменам |
| [`docs/answer-types.md`](docs/answer-types.md) | BA, SA, разработчик | Типы ответов, `answer_spec`, `key`, `scoring_config`, стратегии |
| [`docs/student-submissions.md`](docs/student-submissions.md) | BA, SA, разработчик, тестировщик | Доп. каналы сдачи: комментарий, файлы, код; очередь и экран проверки |
| [`docs/business-events.md`](docs/business-events.md) | BA, SA, разработчик, девопс | Бизнес-события, поля логов, Grafana/Loki/LogQL |
| [`docs/analytics-mastery.md`](docs/analytics-mastery.md) | BA, SA, разработчик, тестировщик | Методика отчёта «успешность по номерам заданий» |
| [`docs/media-storage.md`](docs/media-storage.md) | SA, разработчик, девопс | Хранилище медиа: локальный том и S3, настройка, бэкапы |
| [`docs/fipi-bank-parsing.md`](docs/fipi-bank-parsing.md) | SA, разработчик | Устройство банка ФИПИ, парсер и импорт подборок |
| [`docs/testing.md`](docs/testing.md) | Разработчик, тестировщик, QA | Backend pytest, frontend Vitest, фикстуры, CI, что покрыто |
| [`AGENTS.md`](AGENTS.md) | AI-агенты, разработчики | Краткие правила работы с репозиторием и команд |
| [`DEPLOY.md`](DEPLOY.md) · [`RUNBOOK.md`](RUNBOOK.md) · [`DEVOPS.md`](DEVOPS.md) | Девопс | CI/CD, продакшн, операции, производительность |

---

## Запуск и остановка (dev)

Все команды выполняются из корня репозитория, в PowerShell (Windows) или в
обычном shell на Linux/macOS.

> Пересборка образов, запуск/остановка контейнеров, prod-стек и типовые
> проблемы — в [`RUNBOOK.md`](RUNBOOK.md).

### Запуск всего для тестирования

```powershell
# 1. Backend + БД (PostgreSQL) в Docker
docker compose up -d
docker compose ps            # kege_db и kege_web запущены (healthy)

# 2. Роли и администратор (только при первом запуске / после сброса БД)
docker compose exec -T web python seed.py

# 3. Frontend (в отдельном терминале)
cd frontend
npm install                  # один раз
npm run dev                  # http://localhost:3000
```

Готово к тестированию: фронт — http://localhost:3000, Swagger —
http://localhost:8000/docs, логин администратора — `admin` / `admin123`
(смените пароль после первого входа).

### Остановка

**Frontend** — `Ctrl+C` в терминале `npm run dev`. Либо убить процесс по порту:

```powershell
Get-NetTCPConnection -LocalPort 3000 -State Listen -ErrorAction SilentlyContinue |
  ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }
```

**Backend + БД** — три уровня «жёсткости»:

```powershell
docker compose stop        # остановить контейнеры. Данные БД сохраняются
docker compose down        # удалить контейнеры/сеть. Том с данными сохраняется
docker compose down -v     # УДАЛИТЬ контейнеры И том с данными БД (все данные пропадут)
```

Отдельные сервисы: `docker compose stop web`, `docker compose stop db`,
`docker compose start web db`.

### Сброс БД с удалением данных

```powershell
docker compose down -v      # удаляет том kege_kege_pgdata со всеми данными
docker compose up -d        # чистая БД; миграции Alembic применяются при старте web
docker compose exec -T web python seed.py   # роли и admin/admin123 заново
```

> `down -v` удаляет только тома этого проекта. Чужие тома в системе не затрагиваются.

### Полезное

```powershell
docker compose ps                          # статус контейнеров
docker compose logs -f web                 # логи backend в реальном времени
docker compose exec -T web python -m pytest -q          # все backend-тесты
docker compose exec -T web python import_kim_manual.py 25221507   # ручной импорт КИМ
docker volume ls                           # список томов
```

### Логи и мониторинг (Loki + Grafana + Alloy)

По умолчанию dev-backend пишет обычные текстовые логи. Чтобы смотреть их в
Grafana, поднимите стек мониторинга: **Loki** (хранилище), **Grafana**
(веб-интерфейс) и **Alloy** (сборщик stdout контейнеров).

```powershell
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up -d

# Grafana:  http://localhost:3001   (admin / admin)
# Loki API: http://localhost:3100  (для отладки запросов)
```

Надстройка `docker-compose.monitoring.yml` включает у backend структурированные
JSON-логи (`--log-config app/core/logging_config.json`). Именно их Alloy
раскладывает по полям, а `level` (`info` / `warning` / `error`) становится
меткой. SQL-логи в этом режиме по умолчанию выключены (вернуть:
`$env:SQL_ECHO='true'`). Остановка — тот же compose с `down`.

Отдельных Grafana-панелей для бизнес-событий нет: они видны в логовых панелях
как JSON со строками `"logger":"app.events"` и `"event":"..."`, а фильтровать их
удобнее в Explore через LogQL. Подробнее —
[`monitoring/README.md`](monitoring/README.md) и
[`docs/business-events.md`](docs/business-events.md).

---

## API

Все прикладные роутеры живут под `/api/v1`; `GET /health` — проверка приложения
и БД. Полная карта по доменам — [`docs/api-overview.md`](docs/api-overview.md),
точные контракты — OpenAPI (`/docs`, `/openapi.json`) при `DOCS_ENABLED=true`.

| Домен | Основные префиксы |
|-------|-------------------|
| Аутентификация и профиль | `/api/v1/auth` |
| Пользователи, группы, профили учеников | `/api/v1/users`, `/api/v1/groups`, `/api/v1/student-sources` |
| Предметы и профили | `/api/v1/subjects` |
| Задания, база знаний, стимулы, конструктор | `/api/v1/tasks`, `/api/v1/knowledge`, `/api/v1/stimuli` |
| Назначения | `/api/v1/assignments` |
| Попытки и прохождение | `/api/v1/attempts` |
| Проверка Части 2, рубрики, шкалы | `/api/v1/reviews`, `/api/v1/tasks/{id}/rubric`, `/api/v1/score-scales` |
| Файлы и медиа | `/api/v1/files`, `/api/v1/media` |
| Уведомления | `/api/v1/notifications` |
| Аналитика | `/api/v1/analytics` |
| Календарь | `/api/v1/calendar` |

В продакшене интерактивная документация обычно отключена (`DOCS_ENABLED=false`).

---

## Режимы прохождения и оценивание

Режим задаётся у **назначения** (поле `mode`), а не у варианта, поэтому один и
тот же вариант можно выдать и как тренировку, и как проверочную, и как станцию
КЕГЭ.

| Режим | Как проходит ученик | Проверка |
|-------|---------------------|----------|
| `trainer` (тренажёр) | По одному заданию; кнопка «Ответить» проверяет задание сразу | `POST /attempts/{id}/check` — ответ сохраняется немедленно; можно изменить ответ и ответить заново, засчитывается последний |
| `exam` (проверочная) | Заполняет все ответы, затем «Отправить ответы» | `POST /attempts/{id}/submit` — итоговый балл и разметка «верно / частично / неверно». Поштучная проверка запрещена |
| `simulation` (станция КЕГЭ) | Полноэкранная имитация экзамена: бланк регистрации (13 цифр), инструкция, подтверждение, код активации `1597`, таймер, палитра и вертикальный список заданий; сдача в конце | Как в `exam`: `POST /attempts/{id}/submit`, поштучная проверка запрещена |

Назначение может задавать `duration_minutes` — длительность экзамена от начала
попытки; `deadline` при этом остаётся жёсткой границей. Без `duration_minutes`
действует `deadline`, а если его нет — длительность предмета.

**Баллы.** Обычные задания весят 1 первичный балл. Задания №26 и №27 ЕГЭ по
информатике оцениваются в 2 балла, ответ в них — два значения через пробел:
если верно хотя бы одно — `partial` (1 балл), если оба — `correct` (2 балла).
Логика вынесена в `app/core/grading.py`.

Результаты:

- ученик видит статус каждого задания (`correct`/`partial`/`incorrect`/нет ответа);
- **правильный ответ** показывается только когда в назначении включён
  `show_answers` (`answers_revealed: true`);
- в тренажёре верный ответ раскрывается сразу при `show_answers`;
- авторское решение управляется `show_solution`, `solution_from_attempt`;
  результаты ручной проверки — `show_review`.

**Табличный ввод (задания 25–27).** В интерфейсе прохождения ответ задания 25
вводится в таблицу 10×2, заданий 26 и 27 — в таблицу 1×2; вставленный из консоли
текст вида `123 345` раскладывается по ячейкам. Проверка
(`app/core/grading.py`) приводит любые разделители — пробелы, реальные переводы
строк и буквенные `\n` — к одному пробелу, поэтому ответ ученика совпадает с
ключом независимо от способа ввода.

Как устроены ответы заданий (`answer_type`, ключ, `answer_spec`,
`scoring_config`) — [`docs/answer-types.md`](docs/answer-types.md).

---

## Шкала перевода и аналитика по критериям

**Шкала перевода** (`score_scales`) сопоставляет первичный балл тестовому баллу
ЕГЭ (0–100). Шкала задаётся отдельно для каждого предмета и года экзамена:
первичные баллы не повторяются и не превышают максимум, тестовые баллы не
убывают с ростом первичного. Если для запрошенного первичного балла строки нет,
берётся строка с наибольшим `primary_score <=` запрошенного.

Максимум первичного балла настраивается вместе со шкалой (поле
`max_primary_score` в `PUT /api/v1/score-scales`) и хранится в
`score_scale_settings` для пары (предмет, год). Если поле не передано, действует
максимум из профиля предмета: информатика — 29, история — 43, обществознание —
58.

- `GET /api/v1/score-scales` — список шкал (`?subject=`, `?year=`);
- `PUT /api/v1/score-scales` — создать/заменить шкалу целиком вместе с максимумом;
- `GET /api/v1/score-scales/convert?subject=…&year=…&primary_score=…` — перевести
  первичный балл в тестовый (если шкала не задана — `null`).

Изменение шкалы пишет бизнес-событие `score_scale_updated`.

Тестовый балл возвращается в результатах попытки (`POST /attempts/{id}/submit`,
`GET /attempts/`, `GET /attempts/{id}`) и в аналитике
(`GET /analytics/assignments/{id}`, `GET /analytics/variants/{id}`) полем
`test_score`.

**Аналитика по критериям** показывает, какие критерии рубрик Части 2 ученики
снимают чаще всего:

- `GET /api/v1/analytics/criteria?subject=…` — доля выполнения и средний балл по
  каждому критерию (`?test_template_id=`, `?group_id=`);
- `GET /api/v1/analytics/criteria/reasons?subject=…` — типовые причины снятия
  баллов;
- `GET /api/v1/analytics/students/{id}/criteria` — динамика ученика по критериям.

**Успешность по номерам заданий** (`GET /api/v1/analytics/task-mastery`) —
отдельный отчёт с поправкой на сложность номера и объём данных; методика —
[`docs/analytics-mastery.md`](docs/analytics-mastery.md).

---

## Роли и регистрация

Самостоятельной регистрации **нет**. Пользователей создаёт только авторизованный
персонал через `POST /api/v1/users/`:

| Кто создаёт | Кого может создать |
|-------------|--------------------|
| Учитель (`teacher`) | только учеников (`student`) |
| Супер-администратор (`admin`) | учеников (`student`) и учителей (`teacher`) |

Ученики не могут создавать пользователей. Попытка учителя создать учителя или
администратора возвращает `403` (защита от эскалации прав).

### Кто каких пользователей видит

Учитель без роли администратора видит и управляет **только теми учениками,
которых создал сам** (`users.created_by_id`): `GET /users/`, `GET /users/{id}`,
`GET /users/credentials`, `PATCH`/`DELETE /users/{id}`. Чужие ученики в выдаче не
появляются, а попытка изменить/удалить/посмотреть чужого ученика возвращает
`403`. Администратор видит и управляет всеми. Ученик, приглашённый в чужую
группу по коду, виден учителю группы как участник, но его учётной записью
управляет только создатель.

### Пароли учеников

Пароли **не хранятся в открытом виде** — в базе только bcrypt-хеш
(`password_hash`).

- Учитель задаёт пароль вручную **или** просит сгенерировать:
  `POST /api/v1/users/` с `generate_password: true` и `password_policy`.
- Пароль возвращается в ответе **ровно один раз** — при создании
  (`POST /users/`, `POST /users/bulk`) или при сбросе (`PATCH /users/{id}`).
- `GET /api/v1/users/credentials` возвращает логины созданных учеников и флаг
  `must_change_password`; самих паролей там нет.
- Когда ученик меняет пароль (`POST /auth/change-password`), флаг
  `must_change_password` сбрасывается. Забытый пароль учитель сбрасывает через
  `PATCH /users/{id}` и выдаёт новый (показывается один раз).

### Доступ к аналитике и попыткам

Для учителя доступ к данным ученика разрешён, если выполнено **хотя бы одно**:
ученик создан этим учителем (`users.created_by_id`) или состоит хотя бы в одной
группе учителя. Правило применяется к `GET /analytics/students/{id}`,
`GET /analytics/attempts/{id}/details` и `GET /attempts/{id}`. Чужой ученик
недоступен — `403` (защита от IDOR). Логика — `app/api/access.py`
(`can_access_student`).

---

## Frontend (Nuxt UI)

Отдельное SPA в каталоге [`frontend/`](frontend/README.md) на **Nuxt 4 + Nuxt UI
v4** (Tailwind CSS), авторизация по JWT в localStorage.

```bash
cd frontend
npm install
npm run dev      # http://localhost:3000
```

Собранный фронтенд можно поднять и в контейнере (профиль `frontend`):

```powershell
docker compose --profile frontend up -d --build   # фронт на http://localhost:3000
```

Backend должен быть запущен — фронт обращается к `http://localhost:8000`.
Базовый URL задаётся переменной `NUXT_PUBLIC_API_BASE`
(см. `frontend/.env.example`). CORS на backend настраивается `CORS_ORIGINS`.

Реализовано: вход/выход, восстановление сессии, guard маршрутов и ролей,
дашборд с меню по ролям, профиль, группы и ученики, варианты и задания, база
знаний, конструктор, назначения, прохождение (тренажёр / проверочная / станция
КЕГЭ), результаты и разбор, очередь и экран проверки Части 2, аналитика
(включая mastery), календарь, шкалы, предметы, уведомления.

Rich-редактор заданий — `@nuxt/ui` `UEditor` (TipTap/ProseMirror) в обёртке
`frontend/app/components/RichTextEditor.vue`; формулы вводятся через **MathLive**
(`<math-field>`) и рендерятся **KaTeX**. Всё собирается Nuxt, отдельных скриптов
синхронизации статики нет.

---

## Тесты

```bash
# Backend (PostgreSQL должен быть доступен; в Docker — web-контейнер)
docker compose exec -T web python -m pytest -q

# Frontend
cd frontend
npm run test       # vitest run
npm run lint
npx vue-tsc --noEmit
```

Backend: 46 файлов pytest (плюс `conftest.py`), отдельная БД `kege_test`,
сетевые вызовы к kompege.ru и ФИПИ замоканы. Frontend: 20 файлов `*.spec.ts`
(Vitest + happy-dom). Подробности и CI — [`docs/testing.md`](docs/testing.md).

### CI (GitHub Actions)

На каждый push в `main`, тег `v*` и pull request запускается
[`ci.yml`](.github/workflows/ci.yml):

- **backend** — PostgreSQL 16 + `pytest`;
- **frontend** — `npm ci`, `npm run lint`, `npx vue-tsc --noEmit`, `npm run build`;
- **compose** — валидация compose-файлов, Grafana-дашбордов, Alloy и nginx.

Frontend-тесты (Vitest) в CI пока не запускаются — их гоняют локально (см.
[`docs/testing.md`](docs/testing.md)).

---

## CI/CD и деплой в интранет

Полная пошаговая инструкция — в [`DEPLOY.md`](DEPLOY.md). Кратко:

- [`docker-compose.prod.yml`](docker-compose.prod.yml) — продакшн-стек
  (PostgreSQL + backend + frontend + nginx + мониторинг + бэкапы);
- [`.env.prod.example`](.env.prod.example) — образец настроек (секреты, адреса,
  HTTPS, CORS);
- [`frontend/Dockerfile`](frontend/Dockerfile) — сборка фронтенда в отдельный образ;
- [`nginx/`](nginx/) — HTTPS-реверс-прокси: единая точка входа (443), фронтенд и
  API на одном origin; самоподписанный сертификат генерируется при первом запуске;
- [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml) — автоматический
  деплой по тегу `v*` через self-hosted runner на интранет-сервере.

Ручной запуск продакшн-стека на сервере:

```bash
cp .env.prod.example .env    # заполнить SECRET_KEY, пароль БД, SERVER_NAME
docker compose -f docker-compose.prod.yml up -d --build
# открыть https://<SERVER_NAME>  (сертификат по умолчанию самоподписанный)
```

---

## Разработка

- Исходники backend примонтированы в контейнер — правки подхватываются
  автоматически (`uvicorn --reload`).
- `POSTGRES_HOST=db` внутри Docker, `localhost` снаружи.
- Миграции: `docker compose exec web alembic revision --autogenerate -m "..."`,
  затем `alembic upgrade head` (или перезапуск `web`).
- Правила работы с репозиторием и команды — [`AGENTS.md`](AGENTS.md).

Структура:

```
app/
├── api/         # роутеры FastAPI + access.py/deps.py
├── core/        # config, database, security, grading, логи, mastery
├── models/      # SQLAlchemy-модели (models.py)
├── schemas/     # Pydantic-схемы (частично; часть схем — в роутерах)
├── services/    # импорт КИМ/ФИПИ, файлы, медиа, нумерация, финализатор
├── subjects/    # встроенные профили предметов
└── main.py
migrations/      # Alembic-миграции (линейная цепочка)
monitoring/      # Loki + Grafana + Alloy (+ Prometheus/cAdvisor)
nginx/           # HTTPS-реверс-прокси для prod
scripts/         # служебные скрипты (ФИПИ-парсер, бэкапы БД)
tests/           # pytest
frontend/        # Nuxt 4 + Nuxt UI (SPA)
```

---

## Язык документации

Проектная документация ведётся на русском; имена файлов, API, классов,
переменных окружения и технические идентификаторы остаются английскими.
`editor.md` и `llms*.txt` в корне — сторонние/служебные файлы, не проектная
документация.
