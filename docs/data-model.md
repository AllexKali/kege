# Модель данных KEGE Platform

Статус документа: **актуально для основной ветки `main` (тег `v0.20.0`, head миграций `a1b2c3d4e5f7`)**.  
Кабинет репетитора описан в разделе «Следующий этап» — он реализован в коде в отдельной ветке `tutor-cabinet-phase-1`, но в документации основной ветки представлен как запланированное направление развития.

Документ предназначен для бизнес- и системных аналитиков, разработчиков, тестировщиков и девопсов. Он описывает:

- как данные хранятся в PostgreSQL;
- какие таблицы и связи есть;
- какие ограничения накладываются на уровне БД и ORM;
- как мигрирует схема (Alembic);
- что относится к текущему выпуску, а что запланировано.

---

## 1. Стек и общие принципы

| Компонент | Назначение |
|-----------|------------|
| **PostgreSQL 16** | Основная реляционная база данных. Хранит пользователей, задачи, варианты, попытки, файлы и медиа-метаданные. |
| **SQLAlchemy 2.0 (async)** | ORM. Все таблицы описаны в `app/models/models.py` как классы, наследующие `Base`. Асинхронные сессии через `AsyncSession`. |
| **Alembic** | Инструмент миграций. История линейна (один `head`), скрипты в `migrations/versions/`. Применяются автоматически при старте контейнера backend (`alembic upgrade head`). |
| **Media-хранилище** | Файлы физически лежат в каталоге `settings.MEDIA_ROOT` (том Docker `kege_media`) или в S3-совместимом бакете (`MEDIA_STORAGE_BACKEND`). В БД хранятся только метаданные (`MediaAsset`). |
| **JSONB** | Используется для гибких структур: `answer_spec`, `scoring_config`, `submission_config`, `payload`, `steps`, `resources`, `sections`, `task_specs`. |

### Как читать описание таблиц

В разделах 3–5 каждая таблица описывается в таком формате:

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|

После таблицы полей перечислены:
- **FK** — внешние ключи и правило `ondelete`;
- **Индексы** — какие индексы созданы;
- **ORM-связи** — какие отношения настроены в SQLAlchemy;
- **Бизнес-примечания** — правила, которые важно знать аналитику и разработчику.

---

## 2. Словарь сущностей (домен)

Ниже приведены ключевые доменные объекты, которыми оперирует платформа. Они помогают аналитику связывать бизнес-термины с таблицами БД.

| Сущность | Таблицы | Краткое описание |
|----------|---------|------------------|
| **Пользователь** | `users`, `roles`, `user_roles` | Учетная запись в системе. Роли: `admin`, `teacher`, `student`. Самостоятельной регистрации нет — создаётся персоналом. |
| **Предмет** | `subjects`, `subject_profiles`, `subject_task_settings` | Школьный предмет (информатика, история, обществознание). Профиль предмета задаёт максимумы баллов и спецификации задач. |
| **Задание** | `tasks`, `task_files`, `media_assets` | Одно задание КИМ или ручное. Может быть привязано к варианту (экзамен) или существовать само по себе (standalone / без шаблона предмета). |
| **Файл задания** | `task_files` | Вложение к заданию: внешняя ссылка на kompege.ru или загруженный файл в `media_assets`. |
| **Вариант (шаблон теста)** | `test_templates`, `test_template_tasks` | Набор заданий, импортированный с kompege.ru или созданный вручную. Может быть публичным или личным. |
| **Назначение** | `assignments` | Выдача варианта группе или конкретному ученику. Задаёт режим (`trainer` / `exam` / `simulation`), дедлайн, лимит попыток. |
| **Попытка** | `test_attempts`, `student_answers` | Прохождение варианта учеником. Содержит ответы по каждому заданию и итоговый балл. |
| **Вложение сдачи** | `answer_attachments`, `media_assets` | Файл решения, приложенный учеником к ответу. |
| **Проверка Части 2** | `reviews`, `review_criterion_scores`, `review_annotations` | Ручная проверка ответа экспертом: баллы по критериям и журнал замечаний. |
| **Уведомление** | `notifications` | Сообщение ученику о завершённой проверке. |
| **Календарное событие** | `calendar_events`, `calendar_event_overrides` | Занятие, урок, дедлайн. Может быть индивидуальным (ученик) или групповым. Поддерживает повторения и переносы. |
| **Домашнее задание к занятию** | `calendar_homework` | ДЗ, привязанное к конкретному вхождению занятия. Ссылается на назначение или личный вариант либо содержит своё название. |
| **Рубрика / критерий** | `rubrics`, `rubric_criteria` | Описание критериев проверки для развёрнутых ответов (Часть 2). |
| **Шкала перевода** | `score_scales`, `score_scale_settings` | Перевод первичного балла в тестовый (0–100) по предмету и году. |
| **Стимул** | `stimuli` | Вспомогательный материал (текст, изображение) к задаче. |
| **Журнал и отчёт родителю** | `teacher_grade_scales`, `calendar_lesson_records`, `parent_messages`, `student_reports`, `student_report_snapshots` | Индивидуальный журнал ученика и неизменяемая публичная публикация. |

### 3.14. Индивидуальный журнал и отчёт

`calendar_lesson_records` хранит посещение и оценку для пары
`calendar_event_id + occurrence_start + student_id`; допустимы `present`,
`absent`, `late`, `excused`. Шкала учителя по умолчанию 1–5 хранится в
`teacher_grade_scales`. `parent_messages` содержит одно актуальное сообщение
учителя ученику.

`student_reports` хранит только SHA-256 публичного токена (`token_hash`),
срок/отзыв публикации и `hidden_at` (soft-delete/скрытие из списка журнала:
сам отчёт и снимок не удаляются физически). Открытый токен показывается один
раз в ответе на создание отчёта и в БД не сохраняется. `student_report_snapshots`
содержит рассчитанный JSONB-снимок и его SHA-256; внешний ключ и триггер БД
запрещают изменение или удаление снимка.

---

## 3. Описание таблиц

### 3.1. Пользователи и доступ

#### `users`

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `UUID` | PK, `default=uuid.uuid4()` | Идентификатор пользователя |
| `username` | `String(100)` | `UNIQUE`, `NOT NULL` | Логин для входа |
| `password_hash` | `String(255)` | `NOT NULL` | bcrypt-хеш пароля (пароль не хранится открыто) |
| `must_change_password` | `Boolean` | `DEFAULT false`, `NOT NULL` | Флаг: пароль выдан учителем, ученик ещё не сменил |
| `created_by_id` | `UUID` | `FK users.id`, `ON DELETE SET NULL`, `NULL` | Кто создал учётную запись (учитель/админ) |
| `is_active` | `Boolean` | `DEFAULT true`, `NOT NULL` | Заблокирован/активен |
| `created_at` | `DateTime` | `DEFAULT utcnow`, `NOT NULL` | Время создания |

**ORM-связи:** `roles` (многие-ко-многим через `user_roles`), `managed_groups` (группы, где пользователь учитель), `groups` (группы, где пользователь ученик), `student_profile` (один-к-одному).

**Бизнес-примечания:** учитель видит и управляет только теми пользователями, которые созданы им (`created_by_id`), либо состоят в его группах. Администратор видит всех.

#### `notifications`

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `UUID` | PK | Идентификатор уведомления |
| `user_id` | `UUID` | `FK users.id CASCADE`, индекс | Получатель |
| `kind` | `String(32)` | `NOT NULL`, индекс | Тип события (`review_completed`) |
| `title` | `String(255)` | `NOT NULL` | Заголовок |
| `body` | `Text` | `NULL` | Текст ответа/результата |
| `entity_type` | `String(32)` | `NULL` | Тип связанного объекта |
| `entity_id` | `String(64)` | `NULL` | Идентификатор связанного объекта |
| `read_at` | `DateTime` | `NULL`, индекс | Время прочтения |
| `created_at` | `DateTime` | `NOT NULL`, индекс | Время создания |

Уведомление создаётся после завершения проверки учителем и показывается только
его владельцу.

#### `roles`

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `Integer` | PK, autoincrement | Идентификатор роли |
| `name` | `String(50)` | `UNIQUE`, `NOT NULL` | Название роли: `admin`, `teacher`, `student` |

**ORM-связи:** `users` (многие-ко-многим).

#### `user_roles` (таблица связи)

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `user_id` | `UUID` | PK, `FK users.id CASCADE` | Пользователь |
| `role_id` | `Integer` | PK, `FK roles.id CASCADE` | Роль |

---

### 3.2. Предметы и профили

#### `subjects`

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `code` | `String(50)` | PK | Код предмета: `informatics`, `history`, `social_studies` |
| `name` | `String(100)` | `NOT NULL` | Название предмета |
| `is_active` | `Boolean` | `DEFAULT true`, `NOT NULL` | Активен ли предмет для новых вариантов |

#### `subject_profiles`

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `code` | `String(50)` | PK, `FK subjects.code CASCADE` | Код предмета |
| `part1_max` | `Float` | `DEFAULT 0`, `NOT NULL` | Максимум баллов Части 1 |
| `part2_max` | `Float` | `DEFAULT 0`, `NOT NULL` | Максимум баллов Части 2 |
| `default_source` | `String(16)` | `DEFAULT "manual"`, `NOT NULL` | Источник по умолчанию |
| `manual_review` | `Boolean` | `DEFAULT false`, `NOT NULL` | Требуется ли ручная проверка |
| `task_specs` | `JSONB` | `DEFAULT []`, `NOT NULL` | Спецификации задач по номерам |
| `updated_at` | `DateTime` | `DEFAULT utcnow`, `ON UPDATE utcnow`, `NOT NULL` | Время изменения |

**ORM-связи:** `subject` (один-к-одному с `Subject`).

#### `subject_task_settings`

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `Integer` | PK, autoincrement | Идентификатор настройки |
| `subject` | `String(50)` | `FK subjects.code CASCADE`, `NOT NULL`, индекс | Предмет |
| `exam_number` | `Integer` | `NOT NULL` | Номер задания по КИМ |
| `max_score` | `Float` | `NOT NULL` | Максимум баллов за задачу |

**Ограничения:** `UNIQUE(subject, exam_number)`.

#### `user_subjects`

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `Integer` | PK, autoincrement | Идентификатор |
| `user_id` | `UUID` | `FK users.id CASCADE`, `NOT NULL`, индекс | Учитель |
| `subject_code` | `String(50)` | `FK subjects.code CASCADE`, `NOT NULL`, индекс | Предмет |
| `assigned_by` | `UUID` | `FK users.id SET NULL`, `NULL` | Кто назначил предмет |
| `assigned_at` | `DateTime` | `DEFAULT utcnow`, `NOT NULL` | Время назначения |

**Ограничения:** `UNIQUE(user_id, subject_code)`.

**Бизнес-примечания:** учитель видит задачи и варианты только по тем предметам, которые ему назначены через эту таблицу. Администратор имеет доступ ко всем активным предметам.

---

### 3.3. Группы и источники

#### `groups`

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `Integer` | PK, autoincrement | Идентификатор группы |
| `name` | `String(150)` | `NOT NULL` | Название группы |
| `teacher_id` | `UUID` | `FK users.id CASCADE`, `NOT NULL` | Учитель-владелец группы |
| `invite_code` | `String(20)` | `UNIQUE`, `NOT NULL`, индекс | Код для вступления учеников |
| `created_at` | `DateTime` | `DEFAULT utcnow`, `NOT NULL` | Время создания |

**ORM-связи:** `teacher` (пользователь), `students` (многие-ко-многим через `group_students`).

#### `group_students` (таблица связи)

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `group_id` | `Integer` | PK, `FK groups.id CASCADE` | Группа |
| `student_id` | `UUID` | PK, `FK users.id CASCADE` | Ученик |
| `joined_at` | `DateTime` | `DEFAULT utcnow`, `NOT NULL` | Время вступления |

#### `student_sources`

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `Integer` | PK, autoincrement | Идентификатор источника |
| `name` | `String(150)` | `NOT NULL` | Название источника (школа, рекомендация) |
| `note` | `Text` | `NULL` | Комментарий |
| `created_by_id` | `UUID` | `FK users.id SET NULL`, `NULL`, индекс | Кто создал (NULL = общий источник) |
| `created_at` | `DateTime` | `DEFAULT now()`, `NOT NULL` | Время создания |

**Ограничения:** `UNIQUE(created_by_id, name)`.

**Бизнес-примечания:** администратор создаёт общие источники (`created_by_id = NULL`), учитель — личные. Общие видны всем учителям, личные — только создавшему.

---

### 3.4. Профиль ученика (базовый)

#### `student_profiles`

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `student_id` | `UUID` | PK, `FK users.id CASCADE` | Ученик |
| `source_id` | `Integer` | `FK student_sources.id SET NULL`, `NULL`, индекс | Источник прихода |
| `source_note` | `String(255)` | `NULL` | Уточнение источника |
| `category` | `String(16)` | `DEFAULT "regular"`, `NOT NULL` | `regular` — мой студент, `private` — частный |
| `private_basis` | `String(500)` | `NULL` | Основание занятий с частным учеником |
| `payment_type` | `String(16)` | `NULL` | Формат оплаты частного ученика |
| `payment_note` | `String(500)` | `NULL` | Условия оплаты |
| `private_group_id` | `Integer` | `FK groups.id SET NULL`, `NULL`, индекс | Группа частных учеников |
| `created_at` | `DateTime` | `DEFAULT utcnow`, `NOT NULL` | Время создания профиля |
| `updated_at` | `DateTime` | `DEFAULT utcnow`, `ON UPDATE utcnow`, `NOT NULL` | Время изменения |

**ORM-связи:** `student` (пользователь), `source`, `private_group`.

**Бизнес-примечания:** запись создаётся только при первом сохранении профиля. До создания возвращаются значения по умолчанию (`category=regular`).

---

### 3.5. Задачи и файлы

#### `tasks`

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `UUID` | PK, `default=uuid.uuid4()` | Идентификатор задания |
| `external_task_id` | `Integer` | `NULL`, индекс | taskId из JSON kompege.ru (NULL для ручных) |
| `external_guid` | `String(64)` | `NULL`, индекс | GUID задания во внешнем банке (ФИПИ); ключ дедупликации импорта |
| `number` | `Integer` | `NOT NULL`, индекс | Номер задания (1–27) |
| `kb_number` | `Integer` | `NULL` | Порядковый номер в базе знаний |
| `text` | `Text` | `NOT NULL` | HTML-условие задания |
| `key` | `String(255)` | `NOT NULL` | Правильный ответ («ключ») |
| `comment` | `String(255)` | `NULL` | Комментарий/источник |
| `difficulty` | `Integer` | `DEFAULT 0`, `NOT NULL` | Сложность |
| `solve_text` | `Text` | `NULL` | Эталон решения |
| `is_hidden` | `Boolean` | `DEFAULT false`, `NOT NULL` | Скрыто ли задание |
| `is_published` | `Boolean` | `DEFAULT false`, `NOT NULL` | Опубликовано ли задание (импорт без ответа — черновик) |
| `created_at` | `DateTime` | `DEFAULT utcnow`, `NOT NULL` | Время создания |
| `subject` | `String(50)` | `FK subjects.code RESTRICT`, `DEFAULT "informatics"`, `NOT NULL`, индекс | Предмет |
| `exam_number` | `Integer` | `NULL`, индекс | Номер по профилю предмета |
| `part` | `Integer` | `DEFAULT 1`, `NOT NULL` | Часть экзамена: 1 — краткий ответ, 2 — развёрнутый |
| `max_score` | `Float` | `NULL` | Максимум первичных баллов |
| `answer_type` | `String(32)` | `DEFAULT "text"`, `NOT NULL` | Тип ответа: `text`, `table`, `matching`, `gap_table`, `sequence_order`, `multi_select`, `short_text`, `extended` |
| `is_free_response` | `Boolean` | `DEFAULT false`, `NOT NULL` | Признак standalone-задания без шаблона предмета |
| `answer_spec` | `JSONB` | `NULL` | Разметка ввода: метки, варианты, подполя; ключ не хранит |
| `scoring_config` | `JSONB` | `NULL` | Стратегия проверки и её параметры |
| `submission_config` | `JSONB` | `NULL` | Переопределение доп. каналов сдачи для задания (частичный конфиг, наследует вариант); см. `docs/student-submissions.md` |
| `stimulus_id` | `UUID` | `FK stimuli.id SET NULL`, `NULL`, индекс | Общее условие группы заданий |
| `author_id` | `UUID` | `FK users.id SET NULL`, `NULL`, индекс | Автор задания (NULL для импортированных/легаси) |

**Ограничения:**
- `UNIQUE(external_task_id, number)`
- `UNIQUE(id, subject)`
- `UNIQUE(kb_number, subject)`
- `UNIQUE(subject, external_guid)` — дедупликация импорта ФИПИ (NULL не конфликтует)

**ORM-связи:** `files` (связь `TaskFile` с каскадом), `stimulus` (многие-к-одному, `passive_deletes=True`), `media_assets` (через `TaskFile.media_asset`).

**Бизнес-примечания:** `is_free_response = true` означает, что задание не привязано к шаблону предмета (standalone). Поддерживаются все типы ответов, включая `gap_table`. Настройки проверки (`scoring_config`) задаются вручную через `ScoringConfigEditor`. Для автопроверяемых типов (`KEY_REQUIRED_TYPES`) `is_published` можно включить только при непустом `key`; заполнение ключа публикует задание, очистка — снимает с публикации и переводит связанные варианты в черновики. Задания с `external_guid` (ФИПИ) может править (текст, ключ, рубрику) любой учитель с доступом к предмету — это общий курируемый пул; удаление задания и работу с вложениями по-прежнему выполняет только автор или администратор.

#### `task_files`

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `UUID` | PK, `default=uuid.uuid4()` | Идентификатор файла |
| `task_id` | `UUID` | `FK tasks.id CASCADE`, `NOT NULL` | Задание |
| `name` | `String(255)` | `NOT NULL` | Исходное имя файла |
| `relative_url` | `String(500)` | `NOT NULL` | Путь: `/files/...` для kompege или `/api/v1/media/{id}` для загруженного |
| `media_asset_id` | `UUID` | `FK media_assets.id CASCADE`, `NULL`, индекс | Ссылка на загруженный медиа-ресурс (если свой файл) |

**Индексы:** `ix_task_files_media_asset_id` (новый, для вложений).

**Ограничения:** `ON DELETE CASCADE` на `task_id` — удаление задания тянет за собой записи файлов.

**ORM-связи:** `media_asset` — связь многие-к-одному с `MediaAsset` (`cascade="all, delete-orphan", single_parent=True`). При удалении `TaskFile` удаляется и связанный `MediaAsset`, а также физический файл с диска.

**Бизнес-примечания:** если `media_asset_id` заполнен — файл хранится в собственном хранилище (`local` или S3) и раздаётся через `/api/v1/media/{id}` (metadata) и `/api/v1/files/{file_id}` (контент). Если `NULL` — это внешний файл kompege.ru, который скачивается по `relative_url` при каждом запросе.

#### `media_assets`

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `UUID` | PK, `default=uuid.uuid4()` | Идентификатор медиа-ресурса |
| `filename` | `String(255)` | `NOT NULL` | Исходное имя файла |
| `content_type` | `String(100)` | `NOT NULL` | MIME-тип (например, `image/png`, `application/pdf`) |
| `size` | `BigInteger` | `NOT NULL` | Размер в байтах |
| `storage_path` | `String(500)` | `NOT NULL` | Для `local` — имя файла на диске (UUID + расширение), для `s3` — полный ключ объекта (`media/<uuid>.<ext>`) |
| `subject` | `String(50)` | `FK subjects.code SET NULL`, `NULL` | Предмет (опционально; индекса нет) |
| `author_id` | `UUID` | `FK users.id SET NULL`, `NULL` | Кто загрузил |
| `variant_id` | `Integer` | `FK test_templates.id SET NULL`, `NULL`, индекс | К какому варианту привязан (если файл варианта) |
| `answer_id` | `UUID` | `FK student_answers.id SET NULL`, `NULL`, индекс | Вложение ответа ученика (если `scope=answer`) |
| `scope` | `String(16)` | `DEFAULT 'content'`, `NOT NULL` | Область файла: `content` (условие/вариант) или `answer` |
| `checksum` | `String(64)` | `NULL` | SHA-256 содержимого |
| `storage_backend` | `String(16)` | `DEFAULT 'local'`, `NOT NULL` | Бэкенд хранения: `local` (том `MEDIA_ROOT`) или `s3` (объектное хранилище) |
| `created_at` | `DateTime` | `DEFAULT utcnow`, `NOT NULL` | Время загрузки |

**Индексы:** `ix_media_assets_variant_id`, `ix_media_assets_answer_id`,
`ix_media_assets_scope`; индекса по `subject` нет.

**Бизнес-примечания:** физический файл лежит в `MEDIA_ROOT/storage_path` для `local` или в S3-бакете по ключу `storage_path` для `s3` (см. `docs/media-storage.md`). Загрузка ограничена белым списком типов и расширений (`MEDIA_ALLOWED_TYPES`, `MEDIA_ALLOWED_EXTENSIONS`) и лимитом `MEDIA_MAX_BYTES`. SVG при скачивании отдаётся как `attachment`, остальные типы — как `inline`. Для `scope=answer` доступ проверяется по владельцу ответа/доступу преподавателя к ученику и предмету (не по `variant_id`).

---

### 3.6. Варианты, назначения и попытки

#### `test_templates`

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `Integer` | PK, autoincrement | Идентификатор варианта |
| `external_kim` | `Integer` | `UNIQUE`, индекс, `NULL` | Номер КИМ у импортированного варианта |
| `title` | `String` | `NOT NULL` | Название варианта |
| `is_public` | `Boolean` | `DEFAULT false`, `NOT NULL` | Общий или личный |
| `author_id` | `UUID` | `FK users.id`, `NULL` | Автор варианта |
| `is_published` | `Boolean` | `DEFAULT false`, `NOT NULL` | Опубликован ли вариант; черновик нельзя назначать |
| `created_at` | `DateTime` | `DEFAULT utcnow`, `NOT NULL` | Время создания |
| `submission_config` | `JSONB` | `NULL` | Настройки доп. каналов сдачи по умолчанию для заданий варианта (частичный конфиг) |
| ... | ... | ... | subject, kind, year, source и др. |

**Бизнес-примечания:** админ видит все варианты; учитель — общие и свои личные; ученик — вариант, по которому есть попытка. Задания без своего `submission_config` наследуют настройки варианта (умолчания → вариант → задание → снимок попытки). Вариант с `source='fipi'` создаётся черновиком: импорт ФИПИ не содержит ответов, поэтому назначение заблокировано, пока учитель не заполнит ключи и не вызовет `POST /api/v1/tasks/variants/{id}/publish`. Добавление в вариант задания-черновика автоматически снимает публикацию с варианта.

#### `test_template_tasks`

| Поле | Назначение |
|------|------------|
| Связь варианта и задания | Связывает `test_templates.id` и `tasks.id`, хранит порядок и специфику задания внутри варианта |

#### `assignments`

| Поле | Тип | Назначение |
|------|-----|------------|
| `id` | `Integer` PK | Идентификатор назначения |
| `test_template_id` | `Integer` FK | Вариант |
| `group_id` | `Integer` FK, NULL | Группа (если назначение групповое) |
| `student_id` | `UUID` FK, NULL | Ученик (если персональное) |
| `assigned_by` | `UUID` FK | Кто создал назначение |
| `created_at` | `DateTime` | Время создания |
| `mode` | `String` | `trainer` (тренажёр), `exam` (проверочная) или `simulation` (станция КЕГЭ) |
| `start_time` | `DateTime`, NULL | Время начала доступа |
| `soft_deadline` | `DateTime`, NULL | Рекомендуемый срок (не закрывает доступ) |
| `deadline` | `DateTime`, NULL | Жёсткий дедлайн |
| `duration_minutes` | `Integer`, NULL | Длительность экзамена в минутах (от начала попытки; не больше дедлайна) |
| `max_attempts` | `Integer` | Лимит попыток (`NULL` — без ограничений) |
| `show_answers` | `Boolean` | Показывать ли правильные ответы |
| `show_solution` | `Boolean` | Показывать ли авторское решение |
| `solution_from_attempt` | `Integer` | С какой завершённой попытки показывать решение |
| `show_review` | `Boolean` | Показывать ли результаты ручной проверки Части 2 |
| `show_intro` | `Boolean` | Показывать ли вводный слайд |
| `allow_resubmit_part2` | `Boolean` | Разрешить досылать Часть 2 |

**Бизнес-примечания:** ровно одна из `group_id` / `student_id` должна быть заполнена. Учитель без админ-прав управляет только своими назначениями.

#### `test_attempts`

| Поле | Тип | Назначение |
|------|-----|------------|
| `id` | `UUID` PK | Идентификатор попытки |
| `assignment_id` | `Integer` FK, NULL | Назначение |
| `test_template_id` | `Integer` FK | Вариант |
| `student_id` | `UUID` FK | Ученик |
| `attempt_number` | `Integer`, DEFAULT 1 | Номер попытки |
| `started_at` | `DateTime`, DEFAULT utcnow | Начало прохождения |
| `finished_at` | `DateTime`, NULL | Окончание |
| `score` | `Float`, NULL | Итоговый первичный балл |
| `checksum` | `String(32)`, NULL | Контрольная сумма ответов (формат `xx-xx-xx-xx-xx`) для сверки с бланком |

**Индексы:** `(assignment_id, student_id, finished_at, started_at)`, `(student_id, started_at)`, частичный по unfinished attempts.

**Бизнес-примечания:** фоновый финализатор закрывает просроченные попытки пачками по 50 с advisory-lock, чтобы не блокировать таблицу. `finished_at` — физическое завершение; статистическая eligibility по режиму (`trainer`-черновики учитываются, live-only `exam`/`simulation` — нет) вычисляется на чтении (`app/services/stat_eligibility.py`) и не меняет строку. `trainer` по дедлайну не финализируется. Журнал/снимки отчёта получают новые поля `mode`/`finished`/`status`/`stat_eligible`/`is_live_only`, старые неизменяемые снимки не пересчитываются.

#### `student_answers`

| Поле | Тип | Назначение |
|------|-----|------------|
| `id` | `UUID` PK | Идентификатор ответа |
| `attempt_id` | `UUID` FK | Попытка |
| `task_id` | `UUID` FK | Задание |
| `user_answer` | `String(255)`, NOT NULL | Краткий ответ ученика (строка) |
| `is_correct` | `Boolean`, NOT NULL | Признак полного верного ответа (для `partial` — `false`) |
| `payload` | `JSONB`, NULL | Структурированный ответ (поля Части 2) |
| `comment` | `Text`, NULL | Комментарий/вопрос ученика (доп. канал сдачи) |
| `code` | `Text`, NULL | Код решения ученика |
| `code_language` | `String(32)`, NULL | Язык кода (`python`, `cpp` и т.п.) |
| `status` | `String(16)`, DEFAULT "incorrect" | `correct` / `partial` / `incorrect` / `на_проверке` |
| `points` | `Float`, DEFAULT 0 | Начисленные баллы |
| `check_count` | `Integer`, DEFAULT 0 | Количество проверок (тренажёр) |
| `answered_at` | `DateTime`, DEFAULT utcnow | Время последнего сохранения/проверки |

**Ограничения:** `UNIQUE(attempt_id, task_id)`.

**Бизнес-примечания:** `comment`/`code` — дополнительные каналы сдачи; включаются конфигом варианта/задания (`test_templates.submission_config` → `tasks.submission_config`). Пустая строка при сохранении очищает поле. Наличие файлов/кода показывает ответ учителю по `review_policy`, но не переводит Часть 1 в ручную проверку: Часть 1 всегда проверяется автоматически, Часть 2 — всегда вручную.

#### `attempt_task_configs`

Снимок **итогового** `submission_config` задания на момент старта попытки (вариант → задание → умолчания), чтобы правила не менялись во время прохождения.

| Поле | Тип | Назначение |
|------|-----|------------|
| `attempt_id` | `UUID` PK, FK `test_attempts.id CASCADE` | Попытка |
| `task_id` | `UUID` PK, FK `tasks.id CASCADE` | Задание |
| `submission_config` | `JSONB`, `NOT NULL` | Нормализованный конфиг сдачи |
| `created_at` | `DateTime`, `NOT NULL` | Когда снят снимок |

**Ограничения:** составной первичный ключ `(attempt_id, task_id)`; отдельного `id` нет.

#### `answer_attachments`

Вложения к ответу ученика (фото/файл решения).

| Поле | Тип | Назначение |
|------|-----|------------|
| `id` | `UUID` PK | Идентификатор |
| `answer_id` | `UUID` FK `student_answers.id CASCADE` | Ответ-владелец |
| `media_asset_id` | `UUID` FK `media_assets.id RESTRICT` | Файл в хранилище |
| `kind` | `String(16)`, DEFAULT `other` | Тип (`solution`, `screenshot`, `code`, `other`) |
| `caption` | `String(255)`, NULL | Подпись |
| `sort_order` | `Integer`, DEFAULT 0 | Порядок |
| `created_at` | `DateTime`, DEFAULT utcnow | Время загрузки |

**Ограничения:** `UNIQUE(answer_id, media_asset_id)`; индекс по `answer_id`.

**Бизнес-примечания:** физический объект удаляется отдельно от строки БД. Доступ к файлу проверяется по владельцу ответа или доступу преподавателя к ученику и предмету.

---

### 3.7. Календарь

#### `calendar_events`

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `Integer` | PK, autoincrement | Идентификатор события |
| `created_by` | `UUID` | `FK users.id CASCADE`, `NOT NULL`, индекс | Создатель события |
| `group_id` | `Integer` | `FK groups.id CASCADE`, `NULL`, индекс | Группа (для групповых занятий) |
| `student_id` | `UUID` | `FK users.id CASCADE`, `NULL`, индекс | Ученик (для индивидуальных занятий) |
| `title` | `String(200)` | `NOT NULL` | Название |
| `event_type` | `String(50)` | `DEFAULT "Занятие"`, `NOT NULL` | Тип события (занятие, проверочная, своё) |
| `starts_at` | `DateTime` | `NOT NULL`, индекс | Начало |
| `ends_at` | `DateTime` | `NULL` | Окончание |
| `meeting_url` | `String(1000)` | `NULL` | Ссылка на урок |
| `comment` | `Text` | `NULL` | Комментарий |
| `color` | `String(16)` | `DEFAULT "blue"`, `NOT NULL` | Цвет в календаре |
| `recurrence_interval` | `Integer` | `NULL` | Интервал повторения |
| `recurrence_unit` | `String(8)` | `NULL` | `day` / `week` / `month` |
| `recurrence_until` | `Date` | `NULL` | Дата окончания повторений |
| `recurrence_count` | `Integer` | `NULL` | Количество повторений |
| `created_at` | `DateTime` | `DEFAULT func.now()`, `NOT NULL` | Время создания |

**Бизнес-примечания:** ровно одна из `group_id` / `student_id` должна быть заполнена. Групповые занятия не создают записи уроков в кабинете репетитора (следующий этап).

#### `calendar_event_overrides`

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `Integer` | PK, autoincrement | Идентификатор переопределения |
| `event_id` | `Integer` | `FK calendar_events.id CASCADE`, `NOT NULL`, индекс | Событие |
| `occurrence_start` | `DateTime` | `NOT NULL` | Время конкретного вхождения |
| `is_cancelled` | `Boolean` | `DEFAULT false`, `NOT NULL` | Отменено ли вхождение |
| `title`, `event_type`, `starts_at`, `ends_at`, `meeting_url`, `comment`, `color` | разные | `NULL` | Переопределённые значения для этого вхождения |

**Ограничения:** `UNIQUE(event_id, occurrence_start)`.

#### `calendar_homework`

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `Integer` | PK, autoincrement | Идентификатор ДЗ |
| `event_id` | `Integer` | `FK calendar_events.id CASCADE`, `NOT NULL`, индекс | Событие |
| `occurrence_start` | `DateTime` | `NOT NULL` | Время конкретного вхождения (ключ вместе с `event_id`) |
| `assignment_id` | `Integer` | `FK assignments.id SET NULL`, `NULL`, индекс | Ссылка на готовое назначение |
| `variant_id` | `Integer` | `FK test_templates.id SET NULL`, `NULL`, индекс | Ссылка на личный вариант преподавателя |
| `title` | `String(200)` | `NULL` | Своё название ДЗ |
| `comment` | `Text` | `NULL` | Комментарий к ДЗ |
| `sort_order` | `Integer` | `DEFAULT 0`, `NOT NULL` | Порядок внутри вхождения |
| `created_at` | `DateTime` | `DEFAULT func.now()`, `NOT NULL` | Время создания |

**Ограничения:** индекс `(event_id, occurrence_start)`; `CHECK (assignment_id IS NULL OR variant_id IS NULL)` — у ДЗ не может быть одновременно назначения и варианта. На уровне API требуется хотя бы одно из полей: `assignment_id`, `variant_id` или непустой `title`.

**Бизнес-примечания:** ключ вхождения — `(event_id, occurrence_start)`, как у `calendar_event_overrides`. Поэтому каждое занятие серии имеет собственный набор ДЗ. При изменении расписания серии прежние override и ДЗ удаляются, чтобы не оставались записи для несуществующих дат.

---

### 3.8. Рубрики, критерии, проверки, шкалы

#### `rubrics`

Одна рубрика на задание с развёрнутым ответом (уникальный `task_id`).

| Поле | Тип | Назначение |
|------|-----|------------|
| `id` | `UUID` | PK |
| `task_id` | `UUID` | FK `tasks.id CASCADE`, `UNIQUE`, индекс |
| `subject` | `String(50)` | FK `subjects.code RESTRICT`, индекс |
| `author_id` | `UUID` | FK `users.id SET NULL`, NULL |
| `reference_answer` | `Text` | Эталонный ответ (Markdown) для эксперта и, при `show_answers`, ученика |
| `guidance` | `Text` | Указания по оцениванию |
| `typical_reasons` | `JSONB` | Типовые причины снятия баллов (заготовки) |
| `created_at`, `updated_at` | `DateTime` | Время создания/изменения |
| `version` | `Integer` | Версия optimistic locking, увеличивается при каждом изменении |

#### `review_events`

Неизменяемый журнал действий над проверкой. События удаляются вместе с проверкой.

| Поле | Тип | Назначение |
|------|-----|------------|
| `id` | `UUID` | PK |
| `review_id` | `UUID` | FK `reviews.id CASCADE`, индекс |
| `actor_id` | `UUID` | Пользователь, выполнивший действие, FK `users.id SET NULL` |
| `event_type` | `String(32)` | `annotation_added/updated/deleted`, `review_completed/reopened`, `review_mismatch_confirmed` |
| `annotation_id` | `UUID` | Связанное замечание, NULL для событий проверки |
| `payload` | `JSONB` | Снимок значимых параметров события |
| `created_at` | `DateTime` | Время события, индекс |

#### `rubric_criteria`

| Поле | Тип | Назначение |
|------|-----|------------|
| `id` | `UUID` | PK |
| `rubric_id` | `UUID` | FK `rubrics.id CASCADE`, индекс |
| `order` | `Integer` | Порядок критерия; `UNIQUE(rubric_id, order)` |
| `code` | `String(16)` | Код из демоварианта (24.1, 25.2), NULL |
| `title` | `String(255)` | Название критерия |
| `max_points` | `Float` | Максимум баллов |
| `mode` | `String(16)` | `checklist` (баллы по числу верных элементов) или `deduction` (снятие с максимума) |
| `elements` | `JSONB` | Элементы эталона для `checklist` |
| `scale` | `JSONB` | Шкала «число верных элементов → баллы» |
| `cancel_on_wrong` | `Boolean` | Не засчитывать элемент при неверной позиции рядом |
| `penalty` | `JSONB` | Штрафные правила |
| `notes` | `Text` | Пояснение для эксперта |

#### `reviews`

Одна проверка на ответ Части 2 (уникальный `student_answer_id`).

| Поле | Тип | Назначение |
|------|-----|------------|
| `id` | `UUID` | PK |
| `student_answer_id` | `UUID` | FK `student_answers.id CASCADE`, `UNIQUE`, индекс |
| `reviewer_id` | `UUID` | FK `users.id SET NULL`, NULL |
| `status` | `String(16)` | `draft` или `done` |
| `total_score` | `Float` | Итоговый балл по критериям |
| `comment` | `Text` | Комментарий учителя |
| `reopen_count` | `Integer` | Сколько раз проверку открывали заново |
| `last_reopened_at`, `completed_at` | `DateTime` | Метки времени |
| `created_at`, `updated_at` | `DateTime` | Время создания/изменения |

#### `review_criterion_scores`

Баллы по одному критерию с **снимком** кода, названия и максимума критерия:
рубрику можно переписать, а выставленные баллы должны пережить это.

| Поле | Тип | Назначение |
|------|-----|------------|
| `id` | `UUID` | PK |
| `review_id` | `UUID` | FK `reviews.id CASCADE`, индекс |
| `criterion_id` | `UUID` | FK `rubric_criteria.id SET NULL`, NULL |
| `criterion_code`, `criterion_title` | строки | Снимок критерия |
| `max_points`, `points` | `Float` | Максимум и выставленный балл |
| `checked_elements` | `JSONB` | Отмеченные элементы эталона (индексы) |

#### `review_annotations`

Комментарий к фрагменту ответа и/или основание снятия баллов.

| Поле | Тип | Назначение |
|------|-----|------------|
| `id` | `UUID` | PK |
| `review_id` | `UUID` | FK `reviews.id CASCADE`, индекс |
| `criterion_id` | `UUID` | FK `rubric_criteria.id SET NULL`, NULL |
| `criterion_title`, `element_index`, `element_label` | снимок критерия/элемента |
| `points_delta` | `Float` | Сколько баллов снято |
| `reason`, `comment` | `Text` | Причина и комментарий |
| `field`, `start`, `end`, `quote` | фрагмент ответа |
| `attachment_id` | `UUID` | FK `answer_attachments.id CASCADE`, NULL — замечание к фото |
| `image_x/y/width/height` | `Float` | Рамка на изображении в координатах [0..1] |
| `created_at`, `updated_at` | `DateTime` | Метки времени |

#### `score_scales`

| Поле | Тип | Назначение |
|------|-----|------------|
| `id` | `Integer` | PK |
| `subject` | `String(50)` | FK `subjects.code CASCADE`, индекс |
| `year` | `Integer` | Год экзамена, индекс |
| `primary_score` | `Integer` | Первичный балл |
| `test_score` | `Integer` | Тестовый балл (0–100) |

**Ограничения:** `UNIQUE(subject, year, primary_score)`.

#### `score_scale_settings`

| Поле | Тип | Назначение |
|------|-----|------------|
| `id` | `Integer` | PK |
| `subject` | `String(50)` | FK `subjects.code CASCADE`, индекс |
| `year` | `Integer` | Год |
| `max_primary_score` | `Integer` | Максимум первичного балла для пары предмет+год |

**Ограничения:** `UNIQUE(subject, year)`. Если настройки нет, используется максимум из профиля предмета.

---

### 3.9. Стимулы

#### `stimuli`

| Поле | Тип | Назначение |
|------|-----|------------|
| `id` | `UUID` PK | Идентификатор стимула |
| `external_guid` | `String(64)` | Хэш содержимого из внешнего банка (ФИПИ); ключ дедупликации |
| `kb_number` | `Integer` | Порядковый номер группы в базе знаний (уникален внутри предмета) |
| `subject` | `String(50)` | Предмет |
| `kind` | `String` | Тип: `text`, `image` и др. |
| `title` | `String(255)` | Название/подсказка группы |
| `numbers` | `String(64)` | Подпись номерной группы («19–21»), `NULL` — выводится из состава |
| `content` | `Text` | Содержимое стимула |
| `author_id` | `UUID` | Кто создал |
| `is_public` | `Boolean` | Общий ли стимул |
| `created_at` | `DateTime` | Время создания |

**Ограничения:** `UNIQUE(kb_number, subject)`, `UNIQUE(subject, external_guid)`;
`subject → subjects.code (RESTRICT)`, `author_id → users.id (SET NULL)`.
`tasks.stimulus_id → stimuli.id (SET NULL)`: удаление стимула не удаляет задания,
а лишь отвязывает их.

---

## 4. Следующий этап: кабинет репетитора (запланировано)

> **Важно:** этот раздел описывает функционал, который выносится в отдельную ветку `tutor-cabinet-phase-1` и будет интегрирован в основную ветку в следующем выпуске. В документации текущего выпуска (`v0.20.0`, ветка `main`) кабинет репетитора представлен как **следующий этап проекта**.

Кабинет репетитора расширяет существующий профиль ученика и добавляет 7 новых таблиц. Все таблицы связаны с `users.id` (ученик) через `ON DELETE CASCADE`.

### 4.1. Расширение `student_profiles`

Добавляются следующие nullable-поля:

| Поле | Тип | Назначение |
|------|-----|------------|
| `display_name` | `String(150)` | Имя для кабинета и публичного отчёта |
| `subject_code` | `String(50)`, `FK subjects.code SET NULL` | Основной предмет ученика |
| `status` | `String(16)`, `DEFAULT "active"` | `active` / `paused` / `finished` |
| `start_level` | `String(100)` | Начальный уровень (например, «B1, IELTS 5.0») |
| `lesson_format` | `String(200)` | Формат занятий (например, «онлайн, пн/ср/пт 15:00») |
| `parent_name` | `String(150)` | Имя родителя |
| `parent_phone` | `String(50)` | Телефон родителя |
| `parent_summary` | `Text` | Краткий текст для родителя |
| `meeting_url` | `String(1000)` | Постоянная ссылка на урок |
| `board_url` | `String(1000)` | Онлайн-доска |
| `resources` | `JSONB`, `DEFAULT []` | Список материалов `[{title, url, kind}]` |
| `teacher_note` | `Text` | Внутренняя заметка (ученику не отдаётся) |
| `started_at` | `Date` | Дата начала занятий |

**FK:** `student_profiles.subject_code → subjects.code (ON DELETE SET NULL)`.  
**Индекс:** `ix_student_profiles_subject_code`.

### 4.2. Новые таблицы кабинета репетитора

#### `student_goals` — цели ученика

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `Integer` | PK, autoincrement | Идентификатор цели |
| `student_id` | `UUID` | `FK users.id CASCADE`, `NOT NULL`, индекс | Ученик |
| `title` | `String(255)` | `NOT NULL` | Название цели |
| `current_value` | `String(100)` | `NULL` | Текущее значение |
| `target_value` | `String(100)` | `NULL` | Целевое значение |
| `unit` | `String(32)` | `NULL` | Единица измерения |
| `deadline` | `Date` | `NULL` | Дедлайн цели |
| `status` | `String(16)` | `DEFAULT "active"`, `NOT NULL` | `active` / `done` / `cancelled` |
| `order` | `Integer` | `DEFAULT 0`, `NOT NULL` | Порядок отображения |
| `created_at` | `DateTime` | `DEFAULT now()`, `NOT NULL` | |
| `updated_at` | `DateTime` | `DEFAULT now()`, `ON UPDATE now()`, `NOT NULL` | |

**Индексы:** `ix_student_goals_student_id`, `ix_student_goals_student_status_order (student_id, status, order)`.

#### `student_progress_entries` — замеры прогресса

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `Integer` | PK, autoincrement | Идентификатор замера |
| `student_id` | `UUID` | `FK users.id CASCADE`, `NOT NULL`, индекс | Ученик |
| `metric_key` | `String(64)` | `NOT NULL` | Код метрики (например, `dictation_errors`) |
| `label` | `String(150)` | `NOT NULL` | Человеческое название |
| `unit` | `String(32)` | `NULL` | Единица измерения |
| `direction` | `String(8)` | `DEFAULT "up"`, `NOT NULL` | `up` / `down` (направление улучшения) |
| `target_value` | `Float` | `NULL` | Целевое значение |
| `value` | `Float` | `NOT NULL` | Измеренное значение |
| `measured_at` | `Date` | `NOT NULL` | Дата замера |
| `note` | `Text` | `NULL` | Комментарий |
| `created_at` | `DateTime` | `DEFAULT now()`, `NOT NULL` | |

**Ограничения:** `UNIQUE(student_id, metric_key, measured_at)` — один замер метрики в день.  
**Индексы:** `ix_student_progress_entries_student_id`, `ix_student_progress_student_measured (student_id, measured_at)`.

#### `student_plan_items` — маршрут по месяцам

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `Integer` | PK, autoincrement | Идентификатор пункта |
| `student_id` | `UUID` | `FK users.id CASCADE`, `NOT NULL`, индекс | Ученик |
| `month` | `Date` | `NOT NULL` | Первое число месяца |
| `title` | `String(255)` | `NOT NULL` | Название пункта |
| `description` | `Text` | `NULL` | Описание |
| `goal_id` | `Integer` | `FK student_goals.id SET NULL`, `NULL`, индекс | Связанная цель |
| `status` | `String(16)` | `DEFAULT "planned"`, `NOT NULL` | `planned` / `in_progress` / `done` / `cancelled` |
| `order` | `Integer` | `DEFAULT 0`, `NOT NULL` | Порядок |
| `created_at`, `updated_at` | `DateTime` | `DEFAULT now()`, `ON UPDATE now()` | |

**Индексы:** `ix_student_plan_items_student_id`, `ix_student_plan_items_goal_id`, `ix_student_plan_student_month_order (student_id, month, order)`.

#### `student_packages` — пакеты уроков

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `Integer` | PK, autoincrement | Идентификатор пакета |
| `student_id` | `UUID` | `FK users.id CASCADE`, `NOT NULL`, индекс | Ученик |
| `title` | `String(150)` | `NOT NULL` | Название пакета |
| `lessons_total` | `Integer` | `NOT NULL`, `> 0` | Всего уроков в пакете |
| `amount` | `Numeric(10,2)` | `NULL` | Стоимость |
| `paid_at` | `DateTime` | `NULL` | Дата оплаты |
| `starts_on` | `Date` | `NULL` | Дата начала |
| `ends_on` | `Date` | `NULL` | Дата окончания |
| `status` | `String(16)` | `DEFAULT "active"`, `NOT NULL` | `active` / `finished` / `cancelled` |
| `note` | `Text` | `NULL` | Комментарий |
| `created_at`, `updated_at` | `DateTime` | | |

**Индексы:** `ix_student_packages_student_id`, `ix_student_packages_student_status (student_id, status)`.

**Бизнес-примечания:** `lessons_used` не хранится как отдельное поле — считается как количество уроков с `paid_status = included` и `package_id = id`. Это исключает расхождение счётчика и факта.

#### `lesson_records` — записи уроков (надстройка над `calendar_events`)

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `Integer` | PK, autoincrement | Идентификатор записи |
| `event_id` | `Integer` | `FK calendar_events.id CASCADE`, `NOT NULL`, индекс | Событие календаря |
| `occurrence_start` | `DateTime` | `NOT NULL` | Время конкретного вхождения |
| `topic` | `String(255)` | `NULL` | Тема занятия |
| `status` | `String(16)` | `DEFAULT "planned"`, `NOT NULL` | `planned` / `done` / `no_show` / `cancelled` |
| `paid_status` | `String(16)` | `DEFAULT "unpaid"`, `NOT NULL` | `unpaid` / `paid` / `included` |
| `package_id` | `Integer` | `FK student_packages.id SET NULL`, `NULL`, индекс | Пакет, из которого оплачено |
| `price` | `Numeric(10,2)` | `NULL` | Цена занятия |
| `paid_at` | `DateTime` | `NULL` | Время оплаты |
| `homework_text` | `Text` | `NULL` | Домашнее задание |
| `mastery` | `Integer` | `NULL`, 1–5 | Усвоение материала |
| `teacher_note` | `Text` | `NULL` | Внутренняя заметка учителя |
| `created_at`, `updated_at` | `DateTime` | | |

**Ограничения:** `UNIQUE(event_id, occurrence_start)`.  
**Индексы:** `ix_lesson_records_event_id`, `ix_lesson_records_package_id`, `ix_lesson_records_paid_occurrence (paid_status, occurrence_start)`.

**Бизнес-примечания:** `student_id` не хранится — берётся из `calendar_events.student_id` (одна точка правды). Запись создаётся при первом изменении урока, а не заранее. `paid_status = included` требует `package_id`.

#### `student_tasks` — задания ученику (недельные/разовые)

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `Integer` | PK, autoincrement | Идентификатор задания |
| `student_id` | `UUID` | `FK users.id CASCADE`, `NOT NULL`, индекс | Ученик |
| `lesson_id` | `Integer` | `FK lesson_records.id SET NULL`, `NULL`, индекс | Связанный урок |
| `kind` | `String(16)` | `DEFAULT "weekly"`, `NOT NULL` | `weekly` / `lesson` / `other` |
| `title` | `String(255)` | `NOT NULL` | Название |
| `description` | `Text` | `NULL` | Описание |
| `steps` | `JSONB` | `DEFAULT []`, `NOT NULL` | Шаги выполнения |
| `due_at` | `DateTime` | `NULL` | Дедлайн |
| `status` | `String(16)` | `DEFAULT "assigned"`, `NOT NULL` | `assigned` / `submitted` / `reviewed` / `cancelled` |
| `submission_text` | `Text` | `NULL` | Текст сдачи ученика |
| `feedback` | `Text` | `NULL` | Комментарий учителя |
| `created_at`, `updated_at` | `DateTime` | | |
| `submitted_at` | `DateTime` | `NULL` | Время сдачи |
| `reviewed_at` | `DateTime` | `NULL` | Время проверки |

**Индексы:** `ix_student_tasks_student_id`, `ix_student_tasks_lesson_id`, `ix_student_tasks_student_status_due (student_id, status, due_at)`.

#### `report_share_links` — публичные ссылки отчёта для родителя

| Поле | Тип | Ограничение | Назначение |
|------|-----|-------------|------------|
| `id` | `Integer` | PK, autoincrement | Идентификатор ссылки |
| `student_id` | `UUID` | `FK users.id CASCADE`, `NOT NULL`, индекс | Ученик |
| `created_by_id` | `UUID` | `FK users.id SET NULL`, `NULL`, индекс | Кто создал ссылку |
| `token_hash` | `String(64)` | `UNIQUE`, `NOT NULL`, индекс | SHA-256 от токена |
| `label` | `String(150)` | `NULL` | Метка (например, «Для мамы») |
| `sections` | `JSONB` | `DEFAULT ["progress","goals","lessons","homework"]`, `NOT NULL` | Белый список разделов отчёта |
| `expires_at` | `DateTime` | `NULL` | Срок истечения (по умолчанию 30 дней, максимум 180) |
| `revoked_at` | `DateTime` | `NULL` | Время отзыва |
| `last_accessed_at` | `DateTime` | `NULL` | Последний просмотр |
| `access_count` | `Integer` | `DEFAULT 0`, `NOT NULL` | Счётчик просмотров |
| `pin_hash` | `String(255)` | `NULL` | Зарезервировано под PIN (фаза 2) |
| `created_at`, `updated_at` | `DateTime` | | |

**Индексы:** `ix_report_share_links_student_id`, `ix_report_share_links_created_by_id`, `ix_report_share_links_token_hash (unique)`, `ix_report_share_links_student_revoked (student_id, revoked_at)`.

**Безопасность:**
- Токен генерируется как `secrets.token_urlsafe(32)` (256 бит энтропии).
- В БД хранится **только SHA-256** от токена, сам токен показывается учителю один раз при создании.
- Невалидный, истёкший или отозванный токен → `404` (без подробностей).
- Успешное чтение увеличивает `access_count` и обновляет `last_accessed_at`.
- Ответ содержит только разделы из белого списка `sections`.

---

## 5. Связи и ограничения (текстовое ERD)

Ниже приведено текстовое описание связей между основными таблицами. Это помогает аналитику и тестировщику понимать, как обходятся данные и где возможны IDOR-уязвимости.

```
users 1:N user_roles N:1 roles
users 1:1 student_profiles (student_id PK, ON DELETE CASCADE)
users 1:N created users (created_by_id, ON DELETE SET NULL)
users 1:N groups (teacher_id, ON DELETE CASCADE)
users 1:N calendar_events (created_by, ON DELETE CASCADE)
users 1:N calendar_events (student_id, ON DELETE CASCADE)
users 1:N student_goals (ON DELETE CASCADE)
users 1:N student_progress_entries (ON DELETE CASCADE)
users 1:N student_plan_items (ON DELETE CASCADE)
users 1:N student_packages (ON DELETE CASCADE)
users 1:N student_tasks (ON DELETE CASCADE)
users 1:N report_share_links (student_id, ON DELETE CASCADE)
users 1:N report_share_links (created_by_id, ON DELETE SET NULL)

subjects 1:1 subject_profiles (code PK, ON DELETE CASCADE)
subjects 1:N subject_task_settings (subject, ON DELETE CASCADE)
subjects 1:N user_subjects (subject_code, ON DELETE CASCADE)
subjects 1:N tasks (subject, ON DELETE RESTRICT)

groups 1:N group_students (group_id, ON DELETE CASCADE)
groups 1:N student_profiles (private_group_id, ON DELETE SET NULL)
groups 1:N calendar_events (group_id, ON DELETE CASCADE)

tasks 1:N task_files (task_id, ON DELETE CASCADE)
tasks N:1 stimuli (stimulus_id, ON DELETE SET NULL)
tasks 1:N test_template_tasks
tasks 1:N student_answers (task_id, ON DELETE CASCADE)

test_templates 1:N test_template_tasks
test_templates 1:N test_attempts (test_template_id, ON DELETE CASCADE)

assignments 1:N test_attempts (assignment_id, ON DELETE SET NULL)

calendar_events 1:N lesson_records (event_id, ON DELETE CASCADE)
calendar_events 1:N calendar_event_overrides (event_id, ON DELETE CASCADE)
calendar_events 1:N calendar_homework (event_id, ON DELETE CASCADE)
assignments 1:N calendar_homework (assignment_id, ON DELETE SET NULL)
test_templates 1:N calendar_homework (variant_id, ON DELETE SET NULL)
lesson_records 1:N student_tasks (lesson_id, ON DELETE SET NULL)

student_goals 1:N student_plan_items (goal_id, ON DELETE SET NULL)
student_packages 1:N lesson_records (package_id, ON DELETE SET NULL)
```

> Связи с `student_goals`, `student_progress_entries`, `student_plan_items`,
> `student_packages`, `lesson_records`, `student_tasks`, `report_share_links`
> относятся к кабинету репетитора (ветка `tutor-cabinet-phase-1`, в `main`
> отсутствуют до слияния).

### Правила доступа (кратко)

> Строки про кабинет репетитора и родительскую ссылку относятся к следующему этапу
> (ветка `tutor-cabinet-phase-1`).

| Актор | Что видит |
|-------|-----------|
| **Администратор** | Все пользователи, группы, варианты, попытки, кабинет любого ученика |
| **Учитель** | Только созданных им учеников + учеников из своих групп; свои варианты и назначения; свой кабинет репетитора |
| **Ученик** | Только свои данные: свои попытки, свой кабинет, свои уроки, свои задания |
| **Родитель (по ссылке)** | Только разделы из белого списка `report_share_links.sections`, без логина, телефона, внутренних заметок |

---

## 6. Цепочка миграций Alembic

Все миграции находятся в `migrations/versions/`. История линейна (один `head`, нет ветвлений и слияний).

| Ревизия | Описание | Статус |
|---------|----------|--------|
| `61d9d1cebf7a` | Начальная схема | Применена |
| `...` | Промежуточные миграции (роли, предметы, задачи, календарь, рубрики, медиа, ответы и т.д.) | Применены |
| `e9f0a1b2c3d4` | `student_sources`, `student_profiles` (базовые поля) | Применена |
| `f0a1b2c3d4e5` | `task_files.media_asset_id` + индекс + FK (вложения задач) | Применена |
| `a4c1e2f3b5d6` | `calendar_events.event_type` и `calendar_event_overrides.event_type` | Применена |
| `b4d5e6f7a8b9` | `calendar_homework`: ДЗ на конкретное вхождение занятия | Применена |
| `e1f2a3b4c5d6` | `submission_config`: доп. каналы сдачи (комментарий, файлы, код), `answer_attachments`, `attempt_task_configs` | Применена |
| `e2a3b4c5d6f7` | `test_templates.submission_config`: настройки доп. каналов сдачи на уровне варианта | Применена |
| `f4a5b6c7d8e9` | Уведомления ученика о проверке и ответах учителя (`notifications`) | Применена |
| `a5b6c7d8e9f0` | Комментарии учителя к выделенным фрагментам (`review_annotations.comment`) | Применена |
| `b6c7d8e9f0a1` | Переименование статуса ответа на русский | Применена |
| `c1d2e3f4a5b6` | Импорт ФИПИ: `tasks.external_guid/is_published`, `stimuli.external_guid`, `test_templates.is_published` | Применена |
| `c9d0e1f2a3b4` | `assignments.duration_minutes` — длительность экзамена | Применена |
| `d0e1f2a3b4c5` | Аннотации к изображениям ответа (`review_annotations`) | Применена |
| `a1b2c3d4e5f7` | `test_attempts.checksum` — контрольная сумма ответов | Применена (**head**) |
| `d1a2b3c4e5f6` | **(ветка `tutor-cabinet-phase-1`)** Расширение `student_profiles` + 7 таблиц кабинета репетитора | **В разработке, не в `main`** |

### Команды для работы с миграциями

```bash
# Посмотреть текущие головы (должна быть одна)
python -m alembic heads

# Сгенерировать новую миграцию после изменения моделей
python -m alembic revision --autogenerate -m "описание изменений"

# Применить все миграции до головы
python -m alembic upgrade head

# Откатить на одну миграцию назад
python -m alembic downgrade -1

# Проверить SQL без применения (может падать на старых миграциях с данными)
python -m alembic upgrade head --sql
```

**Бизнес-примечание для девопса:** при старте контейнера `web` в `docker-compose.yml` команда запускается как `alembic upgrade head && uvicorn ...`, поэтому схема применяется автоматически перед стартом приложения.

---

## 7. Что каждый 역할 ищет в этом документе

| Роль | Разделы, на которые опираться |
|------|------------------------------|
| **Бизнес-аналитик** | Раздел 2 (словарь сущностей), Раздел 4 (кабинет репетитора как следующий этап), Раздел 5 (правила доступа) |
| **Системный аналитик** | Раздел 3 (поля, типы, ограничения, FK), Раздел 5 (связи и ERD), Раздел 6 (миграции) |
| **Разработчик** | Раздел 3 (ORM-связи, каскады), Раздел 4 (новые модели и API), Раздел 6 (как добавить миграцию) |
| **Тестировщик** | Раздел 3 (граничные значения, `UNIQUE`, `NULL`), Раздел 5 (правила доступа, IDOR), [`testing.md`](testing.md) (что покрыто тестами) |
| **Девопс** | Раздел 1 (стек, тома), Раздел 6 (миграции при старте), информация о томах `kege_pgdata`, `kege_media` |

---

## 8. Примеры типичных запросов (справочно)

Получить все задачи ученика с вложениями:
```sql
SELECT t.id, t.number, t.text, t.answer_type, tf.name, tf.relative_url
FROM tasks t
LEFT JOIN task_files tf ON tf.task_id = t.id
WHERE t.subject = 'informatics';
```

Проверить, может ли учитель видеть ученика (создал или в группе):
```sql
SELECT 1 FROM users u
LEFT JOIN group_students gs ON gs.student_id = u.id
LEFT JOIN groups g ON g.id = gs.group_id AND g.teacher_id = :teacher_id
WHERE u.id = :student_id
  AND (u.created_by_id = :teacher_id OR g.id IS NOT NULL);
```

Получить последний замер метрики ученика (кабинет репетитора, следующий этап):
```sql
SELECT metric_key, label, value, measured_at
FROM student_progress_entries
WHERE student_id = :student_id
  AND measured_at = (
    SELECT MAX(measured_at) FROM student_progress_entries
    WHERE student_id = :student_id AND metric_key = spe.metric_key
  );
```

---

*Документ актуален для `v0.20.0` (ветка `main`, head миграций `a1b2c3d4e5f7`). Кабинет репетитора развивается в ветке `tutor-cabinet-phase-1` и будет описан в отдельном выпуске документации.*
