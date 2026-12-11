# KEGE Platform API

Backend-платформа для проведения тренировочных вариантов ЕГЭ по информатике (КЕГЭ),
а также по истории и обществознанию.
Импортирует варианты с [kompege.ru](https://kompege.ru), позволяет учителям назначать
их группам, а ученикам — проходить и получать автоматическую проверку.

Стек: **FastAPI · SQLAlchemy 2 (async) · PostgreSQL · Alembic · JWT**.

---

## Документация

| Документ | Для кого | Что внутри |
|----------|----------|------------|
| [`docs/documentation-index.md`](docs/documentation-index.md) | Все | Индекс документации, дорожная карта, быстрый поиск по вопросам |
| [`docs/business-domain.md`](docs/business-domain.md) | BA, SA, тестировщик | Акторы, сущности, процессы, бизнес-правила `BR-*`, состояния, права, кабинет репетитора как следующий этап |
| [`docs/backend-architecture.md`](docs/backend-architecture.md) | SA, разработчик, тестировщик, девопс | Структура `app/`, запуск, конфигурация, БД, права, каталог эндпоинтов, сервисы, тесты |
| [`docs/data-model.md`](docs/data-model.md) | Все | Схема БД: таблицы, поля, FK, индексы, миграции |
| [`docs/api-overview.md`](docs/api-overview.md) | BA, SA, разработчик, тестировщик | Смысловая карта API по доменам |
| [`docs/business-events.md`](docs/business-events.md) | BA, SA, разработчик, девопс | Бизнес-события, поля логов, Grafana/Loki/LogQL |
| [`docs/analytics-mastery.md`](docs/analytics-mastery.md) | BA, SA, разработчик, тестировщик | Методика отчёта «успешность по номерам заданий» |
| [`docs/answer-types.md`](docs/answer-types.md) | BA, SA, разработчик | Типы ответов, `answer_spec`, `key`, `scoring_config` |
| [`DEPLOY.md`](DEPLOY.md) · [`RUNBOOK.md`](RUNBOOK.md) · [`DEVOPS.md`](DEVOPS.md) | Девопс | CI/CD, продакшн, операции, производительность |

---

## Запуск и остановка (dev)

Все команды выполняются из корня репозитория (`\kege`), в PowerShell.

> Пересборка образов, запуск/остановка контейнеров, prod-стек и типовые
> проблемы — в отдельном справочнике [`RUNBOOK.md`](RUNBOOK.md).

### Запуск всего для тестирования

```powershell
# 1. Backend + БД (PostgreSQL) в Docker
docker compose up -d
docker compose ps            # убедиться, что kege_db и kege_web запущены (healthy)
# (необязательно) сразу с мониторингом логов — см. «Логи и мониторинг» ниже:
# docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up -d

# 2. Роли и администратор (только при первом запуске / после сброса БД)
docker compose exec -T web python seed.py

# 3. Frontend (в отдельном терминале)
cd frontend
npm install                  # один раз
npm run dev                  # http://localhost:3000
```

Готово к тестированию: фронт — http://localhost:3000, Swagger — http://localhost:8000/docs,
логин администратора — `admin` / `admin123`.

### Остановка

**Frontend** — в терминале, где запущен `npm run dev`, нажать `Ctrl+C`. Либо убить процесс по порту:

```powershell
Get-NetTCPConnection -LocalPort 3000 -State Listen -ErrorAction SilentlyContinue |
  ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }
```

**Backend + БД** — три уровня «жёсткости»:

```powershell
docker compose stop        # просто остановить контейнеры. Данные БД сохраняются
docker compose down        # остановить и удалить контейнеры/сеть. Том с данными сохраняется
docker compose down -v     # УДАЛИТЬ контейнеры И том с данными БД (все данные пропадут)
```

Отдельные сервисы:

```powershell
docker compose stop web     # только backend
docker compose stop db      # только БД
docker compose start web db # поднять то, что останавливали
```

### Сброс БД с удалением данных

```powershell
docker compose down -v      # удаляет том kege_kege_pgdata со всеми данными
docker compose up -d        # чистая БД; миграции alembic применяются автоматически при старте web
docker compose exec -T web python seed.py   # заново создаёт роли и admin/admin123
```

> `down -v` удаляет только том этого проекта — `kege_kege_pgdata`.
> Другой том в системе (`kompege_pgdata`) не затрагивается.

### Полезное

```powershell
docker compose ps                          # статус контейнеров
docker compose logs -f web                 # логи backend в реальном времени (Ctrl+C — выход)
docker compose exec -T web python -m pytest -q   # прогнать тесты
docker compose exec -T web python import_kim_manual.py 25221507   # ручной импорт КИМ (отладка)
docker volume ls                           # список томов
```

### Логи и мониторинг (Loki + Grafana)

По умолчанию dev-backend пишет обычные текстовые логи — удобно читать в терминале
(`docker compose logs -f web`). Чтобы те же логи смотреть в Grafana, поднимите рядом
стек мониторинга: **Loki** (хранилище), **Grafana** (веб-интерфейс) и **Alloy**
(сборщик stdout контейнеров).

```powershell
# Backend + БД + мониторинг одним заходом
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up -d

# Grafana:  http://localhost:3001   (admin / admin)
# Loki API: http://localhost:3100  (для отладки запросов)
```

Надстройка `docker-compose.monitoring.yml` включает у backend структурированные
JSON-логи (`--log-config app/core/logging_config.json`). Именно их Alloy раскладывает
по полям, а `level` (`info` / `warning` / `error`) становится меткой — по ней в Grafana
строятся фильтры. SQL-логи в этом режиме по умолчанию выключены, чтобы не забивать
Loki (вернуть: `$env:SQL_ECHO='true'` перед запуском). Остановка — тот же compose с
`down`; данные мониторинга лежат в отдельных томах и dev-БД не затрагивают.

Дашборд «KEGE — логи» содержит и панели **бизнес-событий** — вход в систему,
импорт КИМ, старт/сдача попыток, проверка ответов, ошибки скачивания файлов.
Backend пишет их с машиночитаемым полем `event` (`app/core/business_log.py`),
поэтому в Grafana их видно и можно считать отдельно от технических логов.

Подробнее (устройство, метки, дашборд, продакшн-стек) — [`monitoring/README.md`](monitoring/README.md)..

---

## Эндпоинты

| Раздел | Метод и путь | Доступ | Описание |
|--------|--------------|--------|----------|
| Service | `GET /health` | все | Healthcheck (проверка БД) |
| Auth | `POST /api/v1/auth/login` | все | Вход, выдача JWT |
| Auth | `GET /api/v1/auth/me` | авторизованные | Текущий пользователь |
| Auth | `POST /api/v1/auth/change-password` | авторизованные | Смена своего пароля |
| Users | `GET /api/v1/users/` | teacher/admin | Список пользователей (`?role=&search=&limit=&offset=`); учитель — только созданные им |
| Users | `GET /api/v1/users/{id}` | teacher/admin | Карточка пользователя; учитель — только созданного им |
| Users | `POST /api/v1/users/` | teacher/admin | Создать пользователя (пароль явно или `generate_password`+`password_policy`) |
| Users | `POST /api/v1/users/bulk` | teacher/admin | Массово создать учеников, вернуть логины и пароли |
| Users | `GET /api/v1/users/credentials` | teacher/admin | Логины созданных учеников и флаг `must_change_password` (`?group_id=&search=`); пароли не хранятся |
| Users | `PATCH /api/v1/users/{id}` | teacher/admin | Сменить роль, активировать/заблокировать, сбросить пароль; учитель — только созданного им |
| Users | `DELETE /api/v1/users/{id}` | teacher/admin | Удалить (если нет истории) или заблокировать; учитель — только созданного им |
| Groups | `POST /api/v1/groups/` | teacher/admin | Создать группу |
| Groups | `GET /api/v1/groups/` | авторизованные | Свои группы |
| Groups | `GET /api/v1/groups/{id}` | учитель-владелец/admin | Детали группы со списком учеников (ученики состав не видят) |
| Groups | `PATCH /api/v1/groups/{id}` | teacher/admin | Переименовать группу |
| Groups | `DELETE /api/v1/groups/{id}` | teacher/admin | Удалить группу (история попыток сохраняется) |
| Groups | `POST /api/v1/groups/join` | авторизованные | Вступить по инвайт-коду |
| Groups | `POST /api/v1/groups/{id}/students` | teacher/admin | Добавить ученика (по `username` или `student_id`) |
| Groups | `DELETE /api/v1/groups/{id}/students/{sid}` | teacher/admin | Исключить ученика из группы |
| Tasks | `POST /api/v1/tasks/import/{kim_number}` | teacher/admin | Импорт варианта с kompege.ru (`?is_public=true` — общий; по умолчанию личный, виден только автору) |
| Tasks | `GET /api/v1/tasks/variants` | teacher/admin | Список доступных вариантов: общие + свои личные (admin — все); `?scope=shared\|personal` — фильтр по доступу |
| Tasks | `GET /api/v1/tasks/variants/{id}` | teacher/admin | Предпросмотр варианта (задачи, ответы, файлы); чужой личный недоступен |
| Tasks | `PATCH /api/v1/tasks/variants/{id}` | автор/admin | Переименовать и/или сменить доступ варианта (`is_public`) |
| Tasks | `DELETE /api/v1/tasks/variants/{id}` | автор/admin | Удалить вариант (`?force=true` — вместе с историей) |
| Tasks | `PATCH /api/v1/tasks/{id}` | teacher/admin | Правка задачи: ключ, текст, решение, скрытие |
| Tasks | `POST /api/v1/tasks/{id}/files` | автор/admin | Прикрепить загруженный файл к заданию (PDF, документ, таблица, архив, изображение) |
| Tasks | `DELETE /api/v1/tasks/{id}/files/{file_id}` | автор/admin | Удалить файл задания (внешний или загруженный) |
| Assignments | `POST /api/v1/assignments/` | teacher/admin | Назначить вариант группе (`group_id`) **или** ученику (`student_id`); опции: `mode` (`trainer`/`exam`/`simulation`), `start_time`, `deadline`, `max_attempts`, `show_answers`, `allow_resubmit_part2` |
| Assignments | `GET /api/v1/assignments/` | авторизованные | Свои назначения (ученик — групповые и персональные) |
| Assignments | `GET /api/v1/assignments/{id}` | участники | Карточка назначения |
| Assignments | `PATCH /api/v1/assignments/{id}` | автор/admin | Изменить `mode`, `start_time`, `deadline`, `max_attempts`, `show_answers`, `allow_resubmit_part2` |
| Assignments | `DELETE /api/v1/assignments/{id}` | автор/admin | Отменить назначение (история попыток сохраняется) |
| Attempts | `POST /api/v1/attempts/start` | авторизованные | Начать прохождение (проверяются время начала доступа, время окончания, лимит попыток, членство); в ответе — `mode` |
| Attempts | `POST /api/v1/attempts/{id}/submit` | авторизованные | Отправить ответы (upsert); возвращает балл, число верных и частичных ответов, `max_score` и `test_score` (тестовый балл по шкале перевода; `null`, если шкала не задана) |
| Attempts | `PUT /api/v1/attempts/{id}/answers` | авторизованные | Черновик без проверки. Для завершённой попытки при `allow_resubmit_part2` — дописать/переписать **только Часть 2**: прежняя проверка снимается, ответ снова уходит на проверку (`resubmitted: true`) |
| Attempts | `POST /api/v1/attempts/{id}/check` | авторизованные | Проверить **одно** задание (только `mode: trainer`) и сразу сохранить ответ в статистику; поддержан частичный балл (задания 26/27) |
| Attempts | `GET /api/v1/attempts/` | авторизованные | История своих попыток (название варианта, режим, балл, максимум, тестовый балл) |
| Attempts | `GET /api/v1/attempts/{id}` | владелец (после сдачи) / teacher/admin | Разбор попытки со статусами по заданиям и тестовым баллом; `answers_revealed` зависит от `show_answers` назначения |
| Analytics | `GET /api/v1/analytics/assignments/{id}` | teacher/admin | Сводка по назначению: матрица «ученики × задания» со статусами, включая незавершённые тренировки |
| Analytics | `GET /api/v1/analytics/variants/{id}` | teacher/admin | Аналитика по варианту: последняя попытка каждого ученика, `?group_id=` — фильтр по группе |
| Analytics | `GET /api/v1/analytics/students/{id}` | teacher/admin; ученик — себе | Успеваемость ученика |
| Analytics | `GET /api/v1/analytics/groups/{id}/tasks-stats` | teacher/admin | Срез по номерам заданий |
| Analytics | `GET /api/v1/analytics/attempts/{id}/details` | teacher/admin | Разбор попытки |
| Analytics | `GET /api/v1/analytics/criteria` | teacher/admin | Статистика по критериям рубрик; `?subject=` (обязат.), `?test_template_id=`, `?group_id=` |
| Analytics | `GET /api/v1/analytics/criteria/reasons` | teacher/admin | Типовые причины снятия баллов; `?subject=` (обязат.), `?test_template_id=`, `?group_id=` |
| Analytics | `GET /api/v1/analytics/students/{id}/criteria` | teacher/admin; ученик — себе | Динамика ученика по критериям; `?subject=` — фильтр по предмету |
| ScoreScale | `GET /api/v1/score-scales` | teacher/admin | Шкалы перевода первичного балла; `?subject=`, `?year=` — фильтры |
| ScoreScale | `PUT /api/v1/score-scales` | teacher/admin | Создать/заменить шкалу перевода (первичный → тестовый балл) |
| ScoreScale | `GET /api/v1/score-scales/convert` | teacher/admin | Перевести первичный балл в тестовый; `?subject=`, `?year=` (обязат.), `?primary_score=` |
| Files | `GET /api/v1/files/{file_id}` | по UUID файла | Скачать файл задачи (каждый раз тянется с kompege.ru) |
| Files | `GET /api/v1/files/variant/{id}/archive` | по доступу к варианту | Скачать все файлы варианта одним ZIP-архивом |

---

## Режимы прохождения и оценивание

Режим задаётся у **назначения** (поле `mode`), а не у варианта, поэтому один и тот же
вариант можно выдать и как тренировку, и как проверочную, и как станцию КЕГЭ.

| Режим | Как проходит ученик | Проверка |
|-------|---------------------|----------|
| `trainer` (тренажёр) | По одному заданию; кнопка «Ответить» проверяет задание сразу | `POST /attempts/{id}/check` — ответ сохраняется немедленно, учитель видит динамику (красный → зелёный); ученик может изменить ответ и ответить заново, засчитывается последний |
| `exam` (проверочная) | Заполняет все ответы, затем «Отправить ответы» | `POST /attempts/{id}/submit` — итоговый балл и разметка «верно / частично / неверно». В режиме `exam` поштучная проверка `check` запрещена (защита от подглядывания) |
| `simulation` (станция КЕГЭ) | Полноэкранная имитация экзамена: бланк регистрации (13 цифр), инструкция, подтверждение, код активации `1597`, таймер и палитра заданий; сдача в конце | Как в `exam`: `POST /attempts/{id}/submit`, поштучная проверка запрещена |

**Баллы.** Обычные задания весят 1 первичный балл. Задания № 26 и № 27 ЕГЭ по
информатике оцениваются в 2 балла, а ответ в них — два значения через пробел:
если верно хотя бы одно — статус `partial` (1 балл), если оба — `correct` (2 балла).
Логика вынесена в `app/core/grading.py`.

Результаты:
- ученик видит статус каждого задания (`correct`/`partial`/`incorrect`/нет ответа);
- **правильный ответ** показывается только когда в назначении включён `show_answers`
  (`answers_revealed: true`);
- в режиме тренажёра верный ответ раскрывается сразу при `show_answers`.

**Табличный ввод (задания 25–27).** В интерфейсе прохождения ответ задания 25
вводится в таблицу 10×2, заданий 26 и 27 — в таблицу 1×2; вставленный из консоли
текст вида `123 345` раскладывается по ячейкам. Проверка (`app/core/grading.py`)
приводит любые разделители — пробелы, реальные переводы строк и буквенные `\n`
(так записаны таблицы в ключах КИМ для задания 25) — к одному пробелу, поэтому
ответ ученика совпадает с ключом независимо от способа ввода.

### Ответы и ключи

Как устроены ответы заданий (типы `answer_type`, где хранится правильный
ответ-«ключ», формат ответа ученика, стратегии проверки) — отдельный документ
[`docs/answer-types.md`](docs/answer-types.md).

---

## Шкала перевода и аналитика по критериям

**Шкала перевода** (`score_scales`) сопоставляет первичный балл тестовому
баллу ЕГЭ (0–100). Шкала задаётся отдельно для каждого предмета и года экзамена;
строки должны покрывать все первичные баллы от 0 до максимума, тестовые баллы —
не убывать.

Максимум первичного балла настраивается вместе со шкалой (поле
`max_primary_score` в `PUT /api/v1/score-scales`) и хранится в
`score_scale_settings` для пары (предмет, год). Если поле не передано, действует
максимум из профиля предмета: информатика — 29, история — 43, обществознание —
58. Это позволяет вести разные шкалы с собственными максимумами, не меняя код
профиля.

- `GET /api/v1/score-scales` — список шкал (фильтры `?subject=`, `?year=`);
- `PUT /api/v1/score-scales` — создать/заменить шкалу целиком (все строки сразу)
  вместе с максимумом первичного балла;
- `GET /api/v1/score-scales/convert?subject=…&year=…&primary_score=…` — перевести
  конкретный первичный балл в тестовый (если шкала не задана — `null`).

Изменение шкалы пишет бизнес-событие `score_scale_updated` (видно в Grafana).

Тестовый балл возвращается в результатах попытки (`POST /attempts/{id}/submit`,
`GET /attempts/`, `GET /attempts/{id}`) и в строках матрицы аналитики
(`GET /analytics/assignments/{id}`, `GET /analytics/variants/{id}`) полем
`test_score`. Если у варианта не указан год, применяется единственная
настроенная шкала предмета; если шкал несколько или нет — поле равно `null`.

**Аналитика по критериям** (ТЗ, раздел 4.2.5) позволяет учителю видеть, какие
критерии рубрик Части 2 ученики снимают чаще всего:

- `GET /api/v1/analytics/criteria?subject=…` — доля выполнения и средний балл по
  каждому критерию (опционально `?test_template_id=`, `?group_id=`);
- `GET /api/v1/analytics/criteria/reasons?subject=…` — типовые причины снятия
  баллов по критериям (из журнала замечаний проверяющих);
- `GET /api/v1/analytics/students/{id}/criteria` — динамика одного ученика по
  критериям во времени (ученику доступен только его собственный срез).

---

## Политика ролей и регистрация

Самостоятельной регистрации в системе **нет**. Пользователей создаёт только авторизованный
персонал через `POST /api/v1/users/`:

| Кто создаёт | Кого может создать |
|-------------|--------------------|
| Учитель (`teacher`) | только учеников (`student`) |
| Супер-администратор (`admin`) | учеников (`student`) и учителей (`teacher`) |

Ученики (`student`) не могут создавать пользователей вообще. Попытка учителя создать
учителя или администратора возвращает `403` (защита от эскалации прав).

### Кто каких пользователей видит
Учитель без роли администратора видит и управляет **только теми учениками, которых создал
сам** (поле `users.created_by_id`). Это распространяется на:
- `GET /api/v1/users/` — список пользователей;
- `GET /api/v1/users/{id}` — карточку пользователя;
- `GET /api/v1/users/credentials` — список логинов (пароли не хранятся);
- `PATCH` / `DELETE /api/v1/users/{id}` — изменение и удаление.

Чужие ученики в выдаче не появляются, а попытка изменить/удалить/посмотреть чужого ученика
возвращает `403`. Администратор видит и управляет всеми. Ученик, приглашённый в чужую группу
по коду, виден учителю группы как участник группы, но его учётной записью (паролем, ролью,
блокировкой) управляет только его создатель.

### Пароли учеников
Пароли **не хранятся в открытом виде** — в базе только bcrypt-хеш (`password_hash`).
- Учитель задаёт пароль вручную **или** просит сгенерировать:
  `POST /api/v1/users/` с `generate_password: true` и `password_policy`
  (`length`, `digits`, `lowercase`, `uppercase`, `symbols`).
- Пароль возвращается в ответе **ровно один раз** — при создании (`POST /api/v1/users/`,
  `POST /api/v1/users/bulk`) или при сбросе (`PATCH /api/v1/users/{id}`). В этот момент
  учитель копирует его и передаёт ученику.
- `GET /api/v1/users/credentials` возвращает логины **созданных им** учеников и флаг
  `must_change_password` — «пароль выдал учитель, ученик ещё не сменил его сам». Самих
  паролей в этом ответе нет.
- Когда ученик меняет пароль (`POST /api/v1/auth/change-password`), флаг
  `must_change_password` сбрасывается. Если пароль забыт — учитель **сбрасывает** его
  через `PATCH /api/v1/users/{id}` и выдаёт новый (показывается один раз).

> Если учитель забыл выданный пароль, восстановить его нельзя (в этом и смысл) — нужно
> просто сбросить его ещё раз.

### Доступ к аналитике и попыткам
Для учителя (не админа) доступ к данным ученика разрешён, если выполнено **хотя бы одно**:
- ученик **создан этим учителем** (`users.created_by_id`);
- ученик **состоит хотя бы в одной группе учителя**.

Правило применяется к:
- `GET /api/v1/analytics/students/{student_id}` — статистика ученика;
- `GET /api/v1/analytics/attempts/{attempt_id}/details` — разбор попытки;
- `GET /api/v1/attempts/{attempt_id}` — попытка с правильными ответами.

Чужой ученик недоступен — `403` (защита от чтения данных по прямому id, IDOR).
Администратор имеет доступ ко всем. Ученик видит только свои данные, а правильные
ответы — только после сдачи. Логика вынесена в `app/api/access.py`
(`can_access_student`).

---

## Frontend (Nuxt UI)

Отдельное SPA-приложение в каталоге [`frontend/`](frontend/README.md) на
**Nuxt 4 + Nuxt UI v4** (Tailwind CSS), авторизация по JWT в localStorage.

```bash
cd frontend
npm install
npm run dev      # http://localhost:3000
```

Собранный фронтенд можно поднять и в контейнере (профиль `frontend`):

```powershell
docker compose --profile frontend up -d --build   # фронт на http://localhost:3000
```

Backend должен быть запущен (например, `docker compose up -d`) — фронт обращается к
`http://localhost:8000`. Базовый URL задаётся переменной `NUXT_PUBLIC_API_BASE`
(см. `frontend/.env.example`).

Для работы браузера с другого origin на backend включён CORS
(`app/main.py`). Разрешённые источники настраиваются переменной окружения
`CORS_ORIGINS` (список через запятую), по умолчанию — `localhost:3000/3001`.

Реализовано: вход/выход, восстановление сессии, guard маршрутов и ролей,
дашборд-лэйаут с меню по ролям, профиль со сменой пароля и заглушки разделов
(группы, варианты, назначения, ученики, аналитика, пользователи, результаты).

Rich-редактор заданий — TinyMCE (self-hosted) с изображениями, таблицами и
формулами: кнопка «∑» открывает редактор **MathLive**, формула хранится как
LaTeX (`\( … \)` / `\[ … \]`) и рендерится через **KaTeX** на страницах вывода.

---

## Тесты

Автотесты на **pytest** покрывают все эндпоинты (позитивные и негативные сценарии,
проверка прав доступа). Сетевые вызовы к kompege.ru замоканы, тесты используют
отдельную БД `kege_test`.

```bash
# Установить dev-зависимости (один раз)
docker-compose exec web pip install -r requirements-dev.txt

# Запустить все тесты
docker-compose exec web python -m pytest -q
```

Результат: `221 passed`.

### CI (GitHub Actions)

На каждый push и pull request запускается workflow [`ci.yml`](.github/workflows/ci.yml):

- **backend** — поднимает PostgreSQL 16 и прогоняет `pytest`;
- **frontend** — `npm ci`, `npm run lint`, `npx vue-tsc --noEmit`, `npm run build`.

То есть те же проверки, что и локально, но автоматически на каждый коммит.

---

## CI/CD и деплой в интранет

Полная пошаговая инструкция — в [`DEPLOY.md`](DEPLOY.md). Кратко:

- [`docker-compose.prod.yml`](docker-compose.prod.yml) — продакшн-стек (PostgreSQL + backend + frontend + nginx + мониторинг + бэкапы БД);
- [`.env.prod.example`](.env.prod.example) — образец настроек (секреты, адреса, HTTPS, CORS);
- [`frontend/Dockerfile`](frontend/Dockerfile) — сборка фронтенда в отдельный образ (multi-stage);
- [`nginx/`](nginx/) — HTTPS-реверс-прокси: единая точка входа (443), фронтенд и API на одном origin; самоподписанный сертификат генерируется при первом запуске;
- [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml) — автоматический деплой по тегу `v*`
  через self-hosted runner, установленный на интранет-сервере.

Ручной запуск продакшн-стека на сервере:

```bash
cp .env.prod.example .env    # заполнить SECRET_KEY, пароль БД, SERVER_NAME
docker compose -f docker-compose.prod.yml up -d --build
# открыть https://<SERVER_NAME>  (сертификат по умолчанию самоподписанный)
```

---

## Разработка

- Исходники примонтированы в контейнер — правки подхватываются автоматически (`--reload`).
- `POSTGRES_HOST=db` внутри Docker, `localhost` снаружи.
- Миграции: `docker-compose exec web alembic revision --autogenerate -m "..."` затем `alembic upgrade head`.

Структура:

```
app/
├── core/        # config, database, security, логи (JSON + бизнес-события)
├── models/      # SQLAlchemy-модели
├── schemas/     # Pydantic-схемы (частично)
├── services/    # бизнес-логика (импорт КИМ, файлы)
├── api/         # роутеры FastAPI
└── main.py
migrations/      # Alembic-миграции
monitoring/      # Loki + Grafana + Alloy (логи в Grafana)
nginx/           # HTTPS-реверс-прокси для продакшн-стека
scripts/         # служебные скрипты (бэкапы БД)
tests/           # pytest
frontend/        # Nuxt 4 + Nuxt UI (SPA)
```
