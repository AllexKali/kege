# Обзор API KEGE Platform

Статус: **актуально для основной ветки `main` (тег `v0.20.0`)**.

Документ даёт смысловую карту HTTP API: не просто список путей, а группировку по доменам, роли эндпоинтов, типовые сценарии и ограничения доступа. Для точных схем запросов/ответов используйте OpenAPI (`/docs`, `/openapi.json`) в dev-среде или код роутеров в `app/api/`.

Связанные документы: [`backend-architecture.md`](backend-architecture.md), [`business-domain.md`](business-domain.md), [`data-model.md`](data-model.md), [`answer-types.md`](answer-types.md), [`business-events.md`](business-events.md), [`../README.md`](../README.md).

---

## 1. Общие правила API

| Правило | Значение |
|---------|----------|
| Базовый префикс | `/api/v1` для прикладных роутеров |
| Формат | JSON, кроме скачивания файлов/архивов (`Response` с бинарным телом) |
| Аутентификация | JWT Bearer; токен выдаёт `POST /api/v1/auth/login` |
| Авторизация | Роли `admin`, `teacher`, `student` + предметные и объектные проверки (`app/api/access.py`) |
| Время | naive UTC в БД; API принимает/возвращает datetime, фронтенд конвертирует локально |
| Ошибки | `401` — нет/невалидный токен, `403` — нет прав, `404` — объект не найден или недоступен, `409/400` — конфликт или некорректные данные, `503` — временная недоступность БД/блокировки |
| Health | `GET /health` — проверка живости и БД, вне `/api/v1` |
| Документация API | `/docs`, `/redoc`, `/openapi.json` — только если `DOCS_ENABLED=true` |

### Карта доменов

| Домен | Для кого в первую очередь | Основные префиксы |
|-------|---------------------------|-------------------|
| Аутентификация и профиль | Все роли | `/api/v1/auth` |
| Пользователи, группы, профили учеников | Admin, teacher | `/api/v1/users`, `/api/v1/groups`, `/api/v1/student-sources` |
| Предметы и профили | Admin, teacher | `/api/v1/subjects` |
| Задачи, база знаний, стимулы, конструктор | Teacher, admin | `/api/v1/tasks`, `/api/v1/knowledge`, `/api/v1/stimuli` |
| Варианты | Teacher, admin; student косвенно через попытки | `/api/v1/tasks/variants`, `/api/v1/knowledge/variants` |
| Назначения | Teacher, admin; student читает свои | `/api/v1/assignments` |
| Попытки и прохождение | Student, teacher/admin для контроля | `/api/v1/attempts` |
| Проверка Части 2, рубрики, шкалы | Teacher, admin | `/api/v1/reviews`, `/api/v1/tasks/{id}/rubric`, `/api/v1/score-scales` |
| Файлы и медиа | Teacher/admin загружают; доступ по правилам объекта | `/api/v1/files`, `/api/v1/media` |
| Аналитика | Teacher, admin; student — только своя сводка | `/api/v1/analytics` |
| Календарь | Teacher, admin; student читает свой | `/api/v1/calendar` |
| Кабинет репетитора | Teacher, admin, student | *следующий этап, не в `main`* |
| Публичный отчёт | Внешний наблюдатель по ссылке | `/api/v1/public/reports` |

### 3.5. Индивидуальный журнал и отчёты

Учитель или администратор с доступом к ученику работает с
`/api/v1/students/{student_id}/journal`: получает журнал, настраивает шкалу,
сохраняет посещение/оценку занятия и актуальное сообщение. Отчёты создаются и
отзываются через `/api/v1/students/{student_id}/reports`; открытый `token`
возвращается только один раз в ответе на создание, а список отчётов содержит
только метаданные (`id`, `period_from`, `period_to`, `expires_at`, `revoked_at`,
`created_at`) без токена и публичного URL.
`GET /api/v1/public/reports/{token}` не требует JWT и читает только
неизменяемый снимок. Неверный, истёкший и отозванный токен дают одинаковый 404;
ответы имеют `Cache-Control: no-store` и `X-Robots-Tag: noindex, nofollow`.
Журнал и ДЗ используют mode-aware правило: `trainer`-черновик с сохранёнными
ответами участвует в прогрессе (`finished=false`, `is_finished=false`,
`status=in_progress`, `stat_eligible=true`), live-only `exam`/`simulation` не
засчитывает ДЗ и не входит в `dynamics`/`durations`; длительность — только по
завершённым. Новые отчёты получают эти поля в снимке, старые неизменяемые
снимки не меняются.

---

## 2. Аутентификация и сессия

**Назначение:** вход в систему, получение JWT, просмотр своего профиля и смена пароля.

**Ключевые правила:**

- Самостоятельной регистрации нет; пользователей создаёт admin/teacher.
- `POST /login` принимает form-data (`OAuth2PasswordRequestForm`), не JSON.
- JWT содержит `sub=username`; срок жизни — `ACCESS_TOKEN_EXPIRE_MINUTES` (по умолчанию 24 ч).
- Неудачные входы ограничиваются in-memory троттлингом по логину и IP.
- Заблокированный пользователь (`is_active=false`) получает `403`.

| Метод | Путь | Доступ | Смысл |
|-------|------|--------|-------|
| POST | `/api/v1/auth/login` | Публичный | Получить `access_token` по логину/паролю |
| GET | `/api/v1/auth/me` | Авторизованный | Текущий профиль, роли, флаг `must_change_password` |
| POST | `/api/v1/auth/change-password` | Авторизованный | Сменить свой пароль; сбрасывает `must_change_password` |

**Типовой сценарий:** логин → сохранить токен → `GET /me` для определения роли и маршрута → при `must_change_password=true` принудительная смена пароля.

---

## 3. Пользователи, группы и профили учеников

**Назначение:** управление учётными записями, составом групп и педагогическим профилем ученика.

### 3.1. Пользователи

**Ключевые правила:**

- Teacher создаёт только учеников и управляет только теми, кого создал сам (`created_by_id`).
- Admin управляет всеми пользователями.
- Пароль показывается один раз при создании/сбросе; в БД хранится только bcrypt-хеш.
- Удаление пользователя с историей превращается в блокировку.

| Метод | Путь | Доступ | Смысл |
|-------|------|--------|-------|
| GET | `/api/v1/users/` | teacher/admin | Список пользователей с фильтрами |
| GET | `/api/v1/users/credentials` | teacher/admin | Логины созданных учеников и `must_change_password` (пароли не хранятся) |
| GET | `/api/v1/users/{user_id}` | teacher/admin | Карточка пользователя |
| POST | `/api/v1/users/` | teacher/admin | Создать пользователя |
| POST | `/api/v1/users/bulk` | teacher/admin | Массово создать учеников |
| PATCH | `/api/v1/users/{user_id}` | teacher/admin | Изменить роль/активность/сбросить пароль |
| DELETE | `/api/v1/users/{user_id}` | teacher/admin | Удалить или заблокировать при наличии истории |
| GET | `/api/v1/users/{user_id}/subjects` | admin | Предметы, назначенные учителю |
| PUT | `/api/v1/users/{user_id}/subjects` | admin | Задать набор предметов учителю |

### 3.2. Группы

**Ключевые правила:**

- Группа принадлежит преподавателю (`teacher_id`).
- Ученик вступает по инвайт-коду; состав группы ученикам не раскрывается.
- Удаление группы не удаляет историю попыток.

| Метод | Путь | Доступ | Смысл |
|-------|------|--------|-------|
| POST | `/api/v1/groups/` | teacher/admin | Создать группу |
| GET | `/api/v1/groups/` | Авторизованный | Свои группы |
| GET | `/api/v1/groups/{group_id}` | Владелец/admin | Детали группы и состав |
| PATCH | `/api/v1/groups/{group_id}` | teacher/admin | Переименовать группу |
| DELETE | `/api/v1/groups/{group_id}` | teacher/admin | Удалить группу |
| POST | `/api/v1/groups/join` | Авторизованный | Вступить по инвайт-коду |
| POST | `/api/v1/groups/{group_id}/students` | teacher/admin | Добавить ученика в группу |
| DELETE | `/api/v1/groups/{group_id}/students/{student_id}` | teacher/admin | Удалить ученика из группы |

### 3.3. Профили и источники учеников

**Ключевые правила:**

- Профиль ученика — педагогическая карточка (категория, источник, формат оплаты и т.п.).
- Доступ к профилю: создатель ученика или администратор (учитель группы ученика профиль не редактирует).

| Метод | Путь | Доступ | Смысл |
|-------|------|--------|-------|
| GET | `/api/v1/student-sources` | teacher/admin | Список источников учеников |
| POST | `/api/v1/student-sources` | teacher/admin | Создать источник |
| GET | `/api/v1/users/{user_id}/profile` | Создатель/admin | Получить профиль ученика |
| PUT | `/api/v1/users/{user_id}/profile` | Создатель/admin | Обновить профиль ученика |

---

## 4. Предметы и предметные профили

**Назначение:** управление предметами, их структурой и ограничениями для заданий.

**Ключевые правила:**

- Предмет — граница изоляции данных. Teacher видит только назначенные предметы.
- Профиль предмета задаёт структуру экзамена, типы ответов, лимиты баллов и дефолты.
- Изменять настройки предмета и переопределять `max_score` может admin.

| Метод | Путь | Доступ | Смысл |
|-------|------|--------|-------|
| GET | `/api/v1/subjects` | Авторизованный | Список доступных предметов |
| POST | `/api/v1/subjects` | admin | Создать предмет (можно на основе существующего) |
| GET | `/api/v1/subjects/{code}/profile` | Авторизованный | Профиль предмета: части, номера, типы ответов, ограничения |
| PUT | `/api/v1/subjects/{code}/tasks/{exam_number}` | admin | Переопределить максимум баллов для номера задания |
| DELETE | `/api/v1/subjects/{code}/tasks/{exam_number}` | admin | Сбросить переопределение максимума |

---

## 5. Задачи, база знаний, стимулы и конструктор

**Назначение:** создание и обслуживание учебного контента — заданий, общих условий, импортов и авторских материалов.

### 5.1. Задачи и вложения в контексте варианта

| Метод | Путь | Доступ | Смысл |
|-------|------|--------|-------|
| POST | `/api/v1/tasks/import/{kim_number}` | teacher/admin (информатика) | Импортировать вариант КИМ с kompege.ru |
| GET | `/api/v1/tasks/variants` | teacher/admin | Список вариантов (с учётом доступа) |
| GET | `/api/v1/tasks/variants/{variant_id}` | Автор/публичный/admin | Детали варианта с заданиями |
| PATCH | `/api/v1/tasks/variants/{variant_id}` | Автор/admin | Изменить название/публичность/каналы сдачи по умолчанию |
| POST | `/api/v1/tasks/variants/{variant_id}/publish` | Автор/admin | Опубликовать вариант после заполнения ответов |
| DELETE | `/api/v1/tasks/variants/{variant_id}` | Автор/admin | Удалить вариант |
| PATCH | `/api/v1/tasks/{task_id}` | Автор задания/admin; ФИПИ — учитель предмета | Изменить задание, ключ, тип ответа, scoring |
| POST | `/api/v1/tasks/{task_id}/files` | Автор задания/admin | Прикрепить внешний/загруженный файл к заданию |
| DELETE | `/api/v1/tasks/{task_id}/files/{file_id}` | Автор задания/admin | Удалить вложение задания |

### 5.2. База знаний

**Ключевые правила:**

- `kb_number` уникален в рамках предмета.
- Задание с ответами учеников нельзя удалить из базы знаний (`409`).
- Из базы знаний можно собрать вариант или добавить задания в существующий вариант.
- Импорт ФИПИ (`/knowledge/fipi/import`) пополняет базу знаний и не создаёт вариант; задания без ответов приходят черновиками.

| Метод | Путь | Доступ | Смысл |
|-------|------|--------|-------|
| GET | `/api/v1/knowledge/tasks` | teacher/admin | Поиск/фильтрация заданий базы знаний (в том числе `is_draft=true/false` — черновики или опубликованные) |
| POST | `/api/v1/knowledge/tasks` | teacher/admin | Создать задание в базе знаний |
| GET | `/api/v1/knowledge/tasks/{task_id}` | teacher/admin + предмет | Карточка задания |
| PATCH | `/api/v1/knowledge/tasks/{task_id}` | Автор/admin; ФИПИ — учитель предмета | Обновить задание |
| DELETE | `/api/v1/knowledge/tasks/{task_id}` | Автор задания/admin | Удалить задание, если нет ответов учеников |
| POST | `/api/v1/knowledge/variants/from-tasks` | teacher/admin | Создать вариант из выбранных заданий |
| POST | `/api/v1/knowledge/variants/{variant_id}/tasks/bulk` | Автор варианта/admin | Добавить задания из базы в вариант |
| GET | `/api/v1/knowledge/fipi/options` | teacher/admin | Предметы и типы заданий, доступные для импорта с ege.fipi.ru |
| POST | `/api/v1/knowledge/fipi/import` | teacher/admin | Скачать подборку с ege.fipi.ru в базу знаний по теме, типу или номеру задания (`qid`) (UI «Импорт из ФИПИ») |
| POST | `/api/v1/knowledge/kompege-task/import` | teacher/admin | Импортировать одно задание с kompege.ru по его номеру |

### 5.3. Конструктор вариантов

**Назначение:** ручная сборка/редактирование варианта, экспорт, JSON-импорт/дублирование.

**Черновики и публикация:** импорт ФИПИ не содержит ответов, поэтому задания
создаются с `is_published=false`, а вариант — с `is_published=false`. Пока
вариант не опубликован, `POST /api/v1/assignments/` возвращает `409`.
Заполнение ключа автоматически публикует задание; после заполнения всех
автопроверяемых заданий учитель вызывает `/publish`. Добавление черновика в
вариант снимает публикацию с варианта.

| Метод | Путь | Доступ | Смысл |
|-------|------|--------|-------|
| POST | `/api/v1/tasks/variants` | teacher/admin | Создать пустой вариант |
| POST | `/api/v1/tasks/variants/import-fipi` | teacher/admin | Импортировать подборку заданий ФИПИ в вариант (дедупликация по GUID) |
| POST | `/api/v1/tasks/variants/{variant_id}/tasks` | Автор/admin | Добавить задание в вариант |
| DELETE | `/api/v1/tasks/variants/{variant_id}/tasks/{task_id}` | Автор/admin | Убрать задание из варианта |
| POST | `/api/v1/tasks/variants/{variant_id}/reorder` | Автор/admin | Изменить порядок заданий |
| GET | `/api/v1/tasks/variants/{variant_id}/export` | Автор/публичный/admin | Экспортировать вариант |
| POST | `/api/v1/tasks/variants/import-json` | teacher/admin | Импортировать вариант из JSON |
| POST | `/api/v1/tasks/variants/{variant_id}/duplicate` | Автор/admin | Дублировать вариант |
| POST | `/api/v1/tasks/variants/{variant_id}/tasks/{task_id}/duplicate` | Автор/admin | Дублировать задание внутри варианта |
| POST | `/api/v1/tasks/variants/{variant_id}/publish` | Автор/admin | Опубликовать вариант (все задания должны иметь ответы) |

### 5.4. Стимулы (общие условия)

**Ключевые правила:**

- Стимул — общий текст/источник для группы заданий (например, задачи 19–21).
- Удаление стимула может отвязывать/удалять связанные задания в зависимости от режима (см. API).

| Метод | Путь | Доступ | Смысл |
|-------|------|--------|-------|
| POST | `/api/v1/stimuli` | teacher/admin | Создать стимул |
| GET | `/api/v1/stimuli` | teacher/admin | Список стимулов |
| GET | `/api/v1/stimuli/{stimulus_id}` | Авторизованный с доступом | Получить стимул |
| PATCH | `/api/v1/stimuli/{stimulus_id}` | Автор/admin | Обновить стимул |
| DELETE | `/api/v1/stimuli/{stimulus_id}` | Автор/admin | Удалить стимул |

---

## 6. Варианты как учебные объекты

**Назначение:** вариант (`TestTemplate`) — упаковка заданий, которую можно назначать, проходить, анализировать и экспортировать.

**Ключевые правила:**

- Вариант принадлежит предмету; предмет варианта после создания не меняется.
- Видимость: admin — все, teacher — публичные и свои, student — только через свою попытку/разрешённый сценарий.
- Публичный вариант доступен преподавателям для чтения, но не для чужого редактирования.
- Варианты можно создавать вручную, из базы знаний, из JSON или импортом kompege.

**Основные эндпоинты:** см. разделы 5.1–5.3. Ключевые чтения/мутации: `GET/POST/PATCH/DELETE /api/v1/tasks/variants...`, `POST /api/v1/knowledge/variants/from-tasks`, `POST /api/v1/tasks/import/{kim_number}`.

---

## 7. Назначения

**Назначение:** выдать вариант конкретному ученику или группе с правилами доступа, сроками, режимом и политикой показа решений.

**Ключевые правила:**

- У назначения ровно одна цель: `group_id` XOR `student_id`.
- `start_time < soft_deadline < deadline`; `deadline` — жёсткий дедлайн.
- `duration_minutes` задаёт длительность экзамена от начала попытки (1–10080 минут). Если указана, таймер и автосдача считаются по ней, но не позже `deadline`. Без неё действует прежнее правило: `deadline` или длительность предмета.
- `max_attempts` ограничивает число попыток; `null` — без лимита.
- Режим `exam` — без тренажёрной проверки; `trainer` — с `check` и копированием неправильных ответов из прошлой попытки; `simulation` — станция КЕГЭ (полноэкранная имитация экзамена), по проверке ведёт себя как `exam`.
- В ответе назначения есть `external_kim` — номер КИМ из импортированного варианта; станция КЕГЭ использует его в бланке регистрации и шапке.
- Удаление назначения не удаляет историю попыток.

| Метод | Путь | Доступ | Смысл |
|-------|------|--------|-------|
| POST | `/api/v1/assignments/` | teacher/admin | Создать назначение |
| POST | `/api/v1/assignments/bulk` | teacher/admin | Массово создать назначения |
| GET | `/api/v1/assignments/` | Авторизованный | Список назначений по роли/фильтрам |
| GET | `/api/v1/assignments/{assignment_id}` | Авторизованный с доступом | Детали назначения |
| PATCH | `/api/v1/assignments/{assignment_id}` | Автор/admin | Изменить сроки, режим, лимиты, видимость решений |
| DELETE | `/api/v1/assignments/{assignment_id}` | Автор/admin | Отменить назначение |

---

## 8. Попытки и прохождение

**Назначение:** фактическое выполнение варианта учеником, автосохранение, сдача, тренажёрная проверка и получение деталей попытки.

**Ключевые правила:**

- Стартовать может ученик-цель или staff для тестовой проверки.
- `start` идемпотентен по смыслу: если есть незавершённая попытка, она возвращается.
- `submit` идемпотентен: повторная сдача завершённой попытки возвращает сохранённый результат.
- Пустые ответы при сдаче удаляются.
- `check` доступен только в режиме `trainer` и только для незавершённой попытки.
- Дополнительные каналы сдачи (`comment`, `code`, `code_language`, вложения) включаются `tasks.submission_config`; снимок конфига фиксируется в `attempt_task_configs` при старте.
- Вложения ответа загружаются отдельным endpoint'ом; доступ к файлу проверяется по владельцу ответа/преподавателю, не по `variant_id`.
- Просроченные попытки автоматически закрываются фоновым монитором.
- Решения и ответы скрываются в зависимости от назначения, роли и состояния попытки.

| Метод | Путь | Доступ | Смысл |
|-------|------|--------|-------|
| POST | `/api/v1/attempts/start` | Авторизованный | Начать или продолжить попытку |
| PUT | `/api/v1/attempts/{attempt_id}/answers` | Владелец попытки | Сохранить черновик ответов |
| POST | `/api/v1/attempts/{attempt_id}/check` | Владелец, `trainer` | Проверить один ответ без завершения попытки |
| POST | `/api/v1/attempts/{attempt_id}/submit` | Владелец попытки | Сдать попытку |
| POST | `/api/v1/attempts/{attempt_id}/answers/{task_id}/attachments` | Владелец попытки | Загрузить файл/фото решения (`multipart/form-data`: `file`, `kind`, `caption`) |
| DELETE | `/api/v1/attempts/{attempt_id}/answers/{task_id}/attachments/{attachment_id}` | Владелец попытки | Удалить вложение ответа |
| GET | `/api/v1/attempts/` | Авторизованный | Список своих/доступных попыток |
| GET | `/api/v1/attempts/{attempt_id}` | Владелец/staff с доступом | Детали попытки, ответы, видимость решений, вложения |

**Типовой сценарий экзамена:** `start` → периодические `answers` → `submit` → `GET attempt`/аналитика.  
**Типовой сценарий тренажёра:** `start` → `answers`/`check` по задачам → `submit`.  
**Типовой сценарий станции КЕГЭ:** ученик открывает `/exam/{assignment_id}` → бланк регистрации (13 цифр) → инструкция → подтверждение бланка и КИМ → код активации `1597` + `start` → `answers` с таймером → `submit` → итоговая таблица.  
**Типовой сценарий с доп. материалами:** `start` → `answers` (comment/code) → upload attachment → `submit` → очередь проверки.

---

## 9. Проверка Части 2, рубрики и шкалы

**Назначение:** ручная экспертная проверка развёрнутых ответов, критерии оценивания и перевод первичных баллов в тестовые.

### 9.1. Очередь и проверка

| Метод | Путь | Доступ | Смысл |
|-------|------|--------|-------|
| GET | `/api/v1/reviews/queue` | teacher/admin | Активная очередь и архив (`review_state=active/done/all`), включая незавершённые попытки; пустые ответы без текста, файлов, кода и комментария не показываются; фильтры по предмету, группе, назначению, варианту, ученику, заданию и наличию файлов/кода/комментария |
| GET | `/api/v1/reviews/{answer_id}` | teacher/admin с доступом | Экран проверки: условие, ответ ученика, правильный ответ, авторское решение, рубрика |
| PUT | `/api/v1/reviews/{answer_id}` | teacher/admin с доступом | Сохранить черновик проверки |
| POST | `/api/v1/reviews/{answer_id}/complete` | teacher/admin с доступом | Завершить проверку |
| POST | `/api/v1/reviews/{answer_id}/reopen` | teacher/admin с доступом | Переоткрыть завершённую проверку |
| POST | `/api/v1/reviews/{answer_id}/annotations` | teacher/admin с доступом | Добавить аннотацию/замечание |
| PATCH | `/api/v1/reviews/{answer_id}/annotations/{annotation_id}` | teacher/admin с доступом | Изменить аннотацию |
| DELETE | `/api/v1/reviews/{answer_id}/annotations/{annotation_id}` | teacher/admin с доступом | Удалить аннотацию |

### 9.2. Рубрики

| Метод | Путь | Доступ | Смысл |
|-------|------|--------|-------|
| GET | `/api/v1/tasks/{task_id}/rubric` | teacher/admin с доступом к заданию | Получить рубрику задания |
| PUT | `/api/v1/tasks/{task_id}/rubric` | Автор задания/admin | Сохранить рубрику/критерии |

### 9.3. Шкалы перевода баллов

**Ключевые правила:**

- Шкала привязана к предмету и году.
- Перевод первичного балла в тестовый используется в аналитике/результатах, если шкала настроена.

| Метод | Путь | Доступ | Смысл |
|-------|------|--------|-------|
| GET | `/api/v1/score-scales` | teacher/admin | Список шкал |
| PUT | `/api/v1/score-scales` | teacher/admin (по своим предметам) | Создать/заменить шкалу |
| GET | `/api/v1/score-scales/convert` | teacher/admin | Конвертировать первичный балл в тестовый |

---

## 10. Файлы и медиа

**Назначение:** хранение и выдача вложений заданий, медиа-ресурсов и архивов вариантов.

**Ключевые правила:**

- Загрузка медиа ограничена whitelist MIME/расширений и лимитом размера (`MEDIA_MAX_BYTES`).
- Физическое хранение — `MEDIA_STORAGE_BACKEND`: локальный том `MEDIA_ROOT` или S3-совместимый бакет (Beget). Контракт API от этого не меняется; подробности — `docs/media-storage.md`.
- Активное содержимое SVG отдаётся как `attachment`.
- `GET /api/v1/files/{file_id}` доступен по непредсказуемому UUID (без JWT) — это deliberate trade-off для простого скачивания.
- Архив варианта требует доступа к варианту.
- Внешние файлы могут кэшироваться локально (remote cache).
- Файлы ответов ученика (`scope=answer`) загружаются через `/api/v1/attempts/.../attachments` и читаются через `GET /api/v1/media/{media_id}`; доступ проверяется по владельцу ответа или доступу преподавателя к ученику и предмету. Прямое `DELETE /api/v1/media/{media_id}` для таких файлов запрещено — только через endpoint вложения.

| Метод | Путь | Доступ | Смысл |
|-------|------|--------|-------|
| POST | `/api/v1/media` | teacher/admin с доступом к предмету/варианту | Загрузить медиафайл |
| GET | `/api/v1/media/{media_id}` | Авторизованный с доступом к медиа | Скачать/получить медиа |
| DELETE | `/api/v1/media/{media_id}` | Автор/admin | Удалить медиа |
| GET | `/api/v1/files/{file_id}` | По UUID файла | Скачать файл задания |
| GET | `/api/v1/files/variant/{template_id}/archive` | Доступ к варианту | Скачать ZIP-архив файлов варианта |

---

## 10.1. Уведомления

Ученик получает уведомление после завершения проверки ответа учителем. В него
попадает итоговый балл и комментарий учителя, если он был. Уведомления доступны
через ленту в кабинете и не раскрывают файлы без обычной проверки доступа.

| Метод | Путь | Доступ | Смысл |
|-------|------|--------|-------|
| GET | `/api/v1/notifications` | Авторизованный пользователь | Лента уведомлений и число непрочитанных |
| POST | `/api/v1/notifications/{id}/read` | Владелец уведомления | Отметить уведомление прочитанным |
| POST | `/api/v1/notifications/read-all` | Авторизованный пользователь | Отметить все свои уведомления прочитанными |

---

## 11. Аналитика

**Назначение:** агрегированные показатели по ученикам, группам, назначениям, вариантам, попыткам и критериям.

**Ключевые правила:**

- Основные аналитические эндпоинты — для teacher/admin.
- `GET /api/v1/analytics/students/{student_id}` допускает ученика только для самого себя.
- Для teacher доступ к студенту определяется через `can_access_student` (создан им или состоит в его группе).
- Аналитика опирается на попытки, ответы, проверки и шкалы перевода; источником истины остаются таблицы попыток/ответов.
- В интерфейсе из таблицы «ученики × задания» доступны «Разбор» (просмотр попытки) и «Проверить» — переход в очередь ручной проверки с фильтрами `student_id` и `test_template_id`.
- Доступ к варианту проверяется через `has_subject` и `can_access_variant` до выдачи `correct_answer` в метаданных заданий.
- Legacy `GET /analytics/variants/{id}` по умолчанию работает в режиме `mode=all` (видны exam/simulation/trainer); основной `GET /analytics/variants/{id}/overview` по умолчанию — `mode=control` (exam/simulation). Валидация `date_from <= date_to` → 422.
- Пагинация `page`/`page_size` и поле `pagination` применяются только к `GET /analytics/variants/{id}/overview`. Legacy `GET /analytics/variants/{id}` сохраняет прежний контракт и возвращает полный список `submissions` без постраничной обрезки; лимит `MAX_MATRIX_CELLS` действует для обоих эндпоинтов (при превышении → 422).
- Ответ считается содержательным (не `no_answer`), если заполнены `user_answer`, `code`, `comment`, непустой `payload`, есть вложения или выставлены баллы/вердикт. Вложения проверяются пакетно без N+1.
- `на_проверке` не входит в graded-числитель/знаменатель `raw_score_percent` и `distribution`; отдаётся отдельным `pending_count`. `best_by_task` считает raw и distribution по graded-ячейкам, `attempt_id` агрегата всегда `null`; pending из другой попытки учитывается отдельно в `pending_count`/funnel, даже если по заданию есть graded-результат. Обычная строка попытки также считает `score`/`graded_max_score` по graded-ячейкам (без `no_answer` и pending), поэтому `raw_score_percent = score / graded_max_score * 100`; `max_score` остаётся полным максимумом варианта. Если graded-ячеек нет, `score`, `graded_max_score`, `raw_score_percent` равны `null`, строка не попадает в `distribution`.
- `attempt_rule` выбирает попытки из `TestAttempt` до join ответов (включая завершённые попытки без ответов); период `date_from`/`date_to` — параметры типа `date` (день включительно, naive UTC, полуинтервал `[date_from 00:00, date_to + 1 день 00:00)`) и применяется к `TestAttempt` (`started_at >= start`, `coalesce(finished_at, started_at) < end_exclusive`) до выбора попытки — одинаково для `/variants/{id}/overview`, legacy `tasks-stats`, `/task-mastery` и baseline.
- `mastery_percent` в `tasks[]` и `/task-mastery` использует единый baseline: доступные наблюдения предмета по всем ученикам учителя/админа с теми же фильтрами режима/периода/правила попытки, а не только выбранный срез. Обе стороны считают от сырого `base_agg.mean()` (без промежуточного округления `baseline_percent`), при отсутствии baseline используют `0.0` одинаково.
- `answer_content_sql_condition` эквивалентен `answer_has_content`: непустой payload проверяется рекурсивно по JSONB-листьям (пустые `[]`/`{}`/пробельные строки не считаются содержимым); ответ без содержимого, включая пустой `на_проверке`, не попадает в pending/graded ни в overview, ни в `tasks-stats`, ни в `/task-mastery`.
- `status`/`live_status` отражают последнюю попытку ученика (при старой завершённой и новой `in_progress` — `in_progress`), `result_status` — выбранную для оценки попытку; `attempt_id`, баллы, ячейки и длительность берутся по выбранной stat-eligible попытке, `live_attempt_id` — по последней. **Mode-aware eligibility:** `trainer`-черновики входят в raw/tasks/mastery/distribution (`stat_eligible=true`, `is_finished=false`, `draft_count=1`), `exam`/`simulation` незавершённые — только live (`is_live_only=true`, `stat_eligible=false`) и не входят в итоговые метрики. `funnel.in_progress` показывает live-случаи, `funnel.trainer_drafts`/`funnel.live`/`funnel.stat_eligible` разделяют потоки; `funnel.finished` считает физически завершённые строки, `pending_review`/`reviewed` — stat-eligible строки/попытки (`total = stat_eligible_row_units`, pending не входит в reviewed). Воронка считается по полному срезу до `status`-фильтра, а `tasks`/`mastery`/`distribution` — по строкам после `status`-фильтра с `stat_eligible` (`denominator.metrics_rows_count`); live-only строки остаются в таблице/матрице (`denominator.rows_count`). В ответе явно есть `is_finished`, `stat_eligible`, `is_draft`, `is_live_only`, `finished_count`, `draft_count`, `live_count`, `stat_eligible_count` (и алиасы `*_attempts_count`) в `students[]`, `submissions[]`, `matrix.students[]` и `denominator`; длительность (`execution_time_minutes`) — только по `finished_at`. Метаданные последней физической попытки — `latest_attempt_mode`, `latest_is_finished`, `latest_is_draft`, `latest_is_live_only`, `latest_stat_eligible` (id — `live_attempt_id`); это позволяет отличить новый trainer-черновик (`latest_is_live_only=false`, `latest_stat_eligible=true`) от live-only exam/simulation.
- Срез «без группы» для группового назначения отдаёт `group_id=null`, `group_name=null` (ученик не показывается участником группы), исходная группа назначения — в `assignment_group_id` (в `students[]`, `submissions[]` и `matrix.students[]`).
- Счётчики попыток однозначны: `period_attempts_count` — все попытки ученика по назначению в выбранном периоде (включая незавершённые); `selected_attempts_count` — сколько попыток реально взято в расчёт строки (`1` для `last_finished`/`best_finished`/`first_finished` при выбранной завершённой попытке, `1` на строку для `all`, число завершённых попыток агрегата для `best_by_task`); `all_time_attempts_count` — все попытки без фильтра периода; legacy `attempts_count` сохранён: для `last/best/first` равен `period_attempts_count`, для `all` равен `1` на строку. В `denominator` счётчики считаются по уникальным парам `(assignment_id, student_id)` из `filtered_rows` (не дублируются на каждую строку `all`): `period_attempts_count` — попытки периода, `attempts_all_time_count` — все попытки за время, `selected_attempts_count` — сумма выбранных попыток строк, legacy `denominator.attempts_count` — сумма legacy `attempts_count` (для `all` число строк-попыток). `has_attempt` и `submissions_count` согласованы с периодом и не появляются у `not_started`.
- Матрица: `matrix.students[]` и `students[]` содержат стабильный ключ строки в `key`/`id`/`row_key`, `student_id`, `group_id` (фактическая группа, в срезе «без группы» — `null`) и `assignment_group_id` (группа назначения отдельно); `matrix.cells` индексируется `row_key` (различает несколько назначений одного ученика).
- Лимиты аналитики (`student_ids`, строки среза, попытки, ответы, группы ответов, ячейки фактической страницы матрицы) при превышении возвращают 422 с понятным сообщением; тихого усечения нет. Лимит ячеек матрицы проверяется по фактической странице после фильтрации/пагинации.
- `GET /api/v1/analytics/dynamics` (Этап 2): динамика по реальным stat-eligible попыткам (завершённые control + trainer-черновики; live-only `exam`/`simulation` — только `started`/`live`). `subject` обязателен; `student_id` и `group_id` взаимоисключающие (иначе 422); `mode` по умолчанию `control` (`exam`/`simulation`), `trainer` учитывается только явным фильтром. Период `date_from`/`date_to` (день включительно, naive UTC) задаёт когорту по `started_at`: точки `attempts[]`, `group_series` и `task_heatmap` считают только stat-eligible попытки этой когорты (физически завершённые control и сохранённые trainer-черновики; включая начатые в периоде и завершённые после `date_to`; начатые до периода исключаются, даже если завершены внутри него). Live-only незавершённые `exam`/`simulation` в точки и агрегаты не попадают — они видны только в счётчиках `group_time_series` (`started`/`live`). Это отличается от `coalesce(finished_at, started_at)` в overview/task-mastery/tasks-stats. Каждая точка `attempts[]` — сохранённый `TestAttempt` с собственным `attempt_id`, `assignment_id`, баллами (`score` — graded-сумма, `graded_max_score` — graded-знаменатель, `max_score` — полный максимум варианта), `raw_score_percent`, `pending_count`, флагом `selected_by_rule` и признаками `is_finished`, `is_draft`, `status` (`finished`/`in_progress`), `stat_eligible`; синтетических попыток и `best_by_task`-агрегата endpoint не создаёт. Пересдачи одного варианта связываются в серию `series_key = student_id:subject:test_template_id` независимо от `assignment_id`; `attempt_rule=all` (default) возвращает все stat-eligible попытки, другие правила только помечают выбранную точку серии, а агрегаты (`group_series` и `task_heatmap`) считаются только по выбранным. `group_series` (срез по вариантам) агрегирует показатели учеников (сначала сырой процент ученика по выбранным попыткам варианта, затем среднее по ученикам `avg_student_raw_score_percent` и прозрачные суммы `earned/max`), а не сырые ответы; `students_count` — число учеников с graded-данными (знаменатель среднего), `participants_count` — все ученики с выбранными попытками (включая только pending), массив `students` содержит всех участников. `period_granularity=day|week` (default `day`, UTC; неделя начинается с понедельника) задаёт шаг `group_time_series[]`: периоды включаются все, в том числе пустые, `period_start` — дата начала периода UTC, `period_end` — исключительная дата следующего периода. В строке периода: `started`/`completed`/`trainer_drafts`/`live`/`stat_eligible`/`completion_rate` считаются по всем попыткам той же когорты `started_at`, сгруппированным по дате начала (`completed` означает наличие `finished_at`, даже если попытка завершена позже конца периода; `trainer_drafts` — незавершённые `trainer`; `live` — live-only незавершённые `exam`/`simulation`; `stat_eligible = started - live`; `completion_rate = completed / started * 100`, null при `started=0`; `attempt_rule` здесь не применяется), а `attempts` (выбранные правилом stat-eligible попытки периода), `scored_attempts` (из них с graded-данными), `students_count` (ученики с graded-данными — знаменатель `avg_score`), `participants_count` (уникальные ученики с выбранными попытками периода, включая только pending; 0 для пустого периода) и `avg_score` (невзвешенное среднее raw % по ученикам: сырой процент ученика по его выбранным попыткам периода, затем среднее по ученикам; null без graded-данных). Длина диапазона ограничена `MAX_TIME_SERIES_PERIODS` (800 периодов) → 422. `task_heatmap` — таблица `task × variant` за выбранный общий период (без временных корзин), ключуется `subject + test_template_id + task_id + position` (номер — `exam_number`, иначе `Task.number`), поэтому одинаковые номера разных вариантов не схлопываются; в ячейке `earned_points`/`max_points_total`/`raw_score_percent`, отдельные `mastery_percent`, `pending_count`, `no_answer_count` и graded-счётчики без pending. Лимиты: попытки `MAX_ATTEMPT_ROWS`, ячейки тепловой карты `MAX_HEATMAP_ROWS` → 422.

| Метод | Путь | Доступ | Смысл |
|-------|------|--------|-------|
| GET | `/api/v1/analytics/criteria` | teacher/admin | Сводка по критериям |
| GET | `/api/v1/analytics/criteria/reasons` | teacher/admin | Причины/аннотации по критериям |
| GET | `/api/v1/analytics/students` | teacher/admin | Сводка по ученикам |
| GET | `/api/v1/analytics/students/{student_id}` | Ученик сам / teacher/admin с доступом | Сводка по конкретному ученику |
| GET | `/api/v1/analytics/students/{student_id}/tasks` | teacher/admin с доступом | Статистика ученика по заданиям |
| GET | `/api/v1/analytics/students/{student_id}/criteria` | teacher/admin с доступом | Статистика ученика по критериям |
| GET | `/api/v1/analytics/assignments/{assignment_id}` | teacher/admin с доступом | Аналитика по назначению |
| GET | `/api/v1/analytics/variants/{test_template_id}` | teacher/admin с доступом | Legacy-аналитика по варианту (default `mode=all`) |
| GET | `/api/v1/analytics/variants/{test_template_id}/overview` | teacher/admin с доступом | Основной контракт Этапа 1 (default `mode=control`, матрица/KPI/распределение) |
| GET | `/api/v1/analytics/groups/{group_id}/tasks-stats` | teacher/admin с доступом | Статистика группы по заданиям (pending отдельно, `pending_count`) |
| GET | `/api/v1/analytics/attempts/{attempt_id}/details` | teacher/admin с доступом | Детальный разбор попытки |
| GET | `/api/v1/analytics/task-mastery` | teacher/admin | Успешность по номерам: mastery/delta/baseline/trend для scope `subject`/`group`/`student` |
| GET | `/api/v1/analytics/dynamics` | teacher/admin с доступом | Динамика Этапа 2: stat-eligible попытки (завершённые control + trainer-черновики; live-only отдельно), серии пересдач, групповой агрегат, тепловая карта заданий |

---

## 12. Календарь

**Назначение:** планирование занятий/событий преподавателя и привязка к ученикам/группам.

**Ключевые правила:**

- Создание/изменение — teacher/admin.
- Чтение доступно авторизованным пользователям в рамках их видимости.
- Поддерживаются повторяющиеся события и переопределения/отмена вхождений.
- ДЗ привязано к конкретному вхождению `(event_id, occurrence_start)`, а не ко всей серии.
- У вхождения может быть несколько ДЗ. Каждое ссылается на назначение или личный вариант либо содержит своё название; одновременно обе ссылки запрещены.
- Назначение доступно ученику по ссылке; личный вариант отображается ссылкой только преподавателю.
- При изменении расписания серии её override и ДЗ удаляются.
- Назначения попадают в календарь как элементы `kind = assignment`; тип и цвет берутся из режима: `exam` → «Проверочная»/violet, `trainer` → «Тренажёр»/teal, `simulation` → «Станция КЕГЭ»/rose.

| Метод | Путь | Доступ | Смысл |
|-------|------|--------|-------|
| GET | `/api/v1/calendar` | Авторизованный | Список событий в диапазоне (включая `homework[]`) |
| POST | `/api/v1/calendar/events` | teacher/admin | Создать событие |
| PATCH | `/api/v1/calendar/events/{event_id}` | Автор/admin | Изменить событие или вхождение |
| DELETE | `/api/v1/calendar/events/{event_id}` | Автор/admin | Удалить событие или вхождение |
| POST | `/api/v1/calendar/events/{event_id}/homework` | Автор события/admin | Добавить ДЗ к вхождению |
| PATCH | `/api/v1/calendar/homework/{homework_id}` | Автор события/admin | Изменить ДЗ |
| DELETE | `/api/v1/calendar/homework/{homework_id}` | Автор события/admin | Удалить ДЗ |

---

## 13. Кабинет репетитора (следующий этап, не в `main`)

**Статус:** реализуется в ветке `tutor-cabinet-phase-1`, не слит в `main`. В основной ветке эти эндпоинты отсутствуют; раздел описывает целевую доменную группировку следующего этапа.

**Назначение:** рабочее место репетитора для ведения ученика: профиль, цели, прогресс, маршрут, уроки, пакеты, домашние задания, материалы, отчёты.

**Планируемые группы эндпоинтов (ветка):**

| Группа | Префикс/область | Смысл |
|--------|-----------------|-------|
| Кабинет ученика | `/api/v1/tutor/students/...` | Карточка ученика, цели, прогресс, план, уроки, пакеты, задания |
| Мой кабинет ученика | `/api/v1/me/...` | Ограниченный просмотр учеником своих данных и сдача ДЗ |
| Обзор репетитора | `/api/v1/tutor/overview` | Сегодняшние уроки, долги, несданные ДЗ, риски |

**Ключевые правила следующего этапа:**

- Просмотр — создатель ученика, преподаватель его группы или admin.
- Редактирование — создатель ученика или admin.
- Ученик видит только свои данные и не получает `teacher_note`, `price`, `paid_at`.
- Все записи проверяют доступ через `student_id` (защита от IDOR).

---

## 14. Публичный отчёт (следующий этап, не в `main`)

**Статус:** реализуется в ветке `tutor-cabinet-phase-1`, не слит в `main`.

**Назначение:** выдать родителю/наблюдателю ограниченный отчёт по ученику по отзываемой ссылке без создания учётной записи.

**Планируемая модель доступа:**

| Аспект | Правило |
|--------|---------|
| Аутентификация | Нет логина; доступ по токену отчёта |
| Передача токена | Токен в URL fragment (`#`), в API — заголовок `X-Report-Token` (по проекту ветки) |
| Хранение токена | В БД хранится хеш токена (`token_hash`) |
| Срок действия | Ссылка имеет срок и может быть отозвана |
| Видимость | Только разрешённые преподавателем разделы |
| Приватность | Нет внутренних заметок, логина, телефона, данных других учеников |

**Планируемый эндпоинт (ветка):** `GET /api/v1/public/reports` или эквивалентный публичный маршрут чтения отчёта по токену — уточнять по фактической реализации ветки перед слиянием.

---

## 15. Служебные и инфраструктурные эндпоинты

| Метод | Путь | Доступ | Смысл |
|-------|------|--------|-------|
| GET | `/health` | Публичный/инфраструктурный | Проверка приложения и БД |
| GET | `/docs` | Только при `DOCS_ENABLED=true` | Swagger UI |
| GET | `/redoc` | Только при `DOCS_ENABLED=true` | ReDoc |
| GET | `/openapi.json` | Только при `DOCS_ENABLED=true` | OpenAPI-схема |

В продакшене документация обычно отключена (`DOCS_ENABLED=false`).

### История ручной проверки

`GET /api/v1/reviews/{answer_id}/history?limit=100&offset=0` возвращает
историю изменений проверки только staff-пользователю с доступом к ответу.
Ответ содержит `total`, пагинацию и события аннотаций, завершения,
переоткрытия и подтверждённого расхождения.
`PUT /api/v1/reviews/{answer_id}` и `POST .../complete` принимают `version`;
устаревшая версия получает `409 review_version_stale`. Ответ проверки содержит
актуальную `version`.

---

## 16. Как пользоваться этим обзором

1. Определите домен по задаче пользователя или изменению.
2. Откройте соответствующий раздел и проверьте ключевые правила доступа.
3. Для точных полей запроса/ответа перейдите в роутер `app/api/<domain>.py` или OpenAPI.
4. Для бизнес-ограничений проверьте [`business-domain.md`](business-domain.md).
5. Для данных и связей — [`data-model.md`](data-model.md).
6. Для наблюдаемости действий — [`business-events.md`](business-events.md).
