# Дополнительные поля ответа, вложения и код

Статус: **этап 1 реализован**. Документ описывает, как добавить в задания необязательные каналы сдачи: комментарий-вопрос ученика, файлы/картинки решения и код. Он не заменяет `docs/answer-types.md`: типы ответов остаются как есть, речь о **надстройке над ответом**.

Актуально для `main` (тег `v0.13.0`, head миграций `e1f2a3b4c5d6`). Реализованы схема БД, конфиг задания, загрузка файлов, сохранение кода и отображение в проверке; объектное хранилище, запуск кода и запись процесса остаются следующими этапами.

Связанные документы: [`answer-types.md`](answer-types.md), [`data-model.md`](data-model.md), [`backend-architecture.md`](backend-architecture.md), [`api-overview.md`](api-overview.md), [`business-events.md`](business-events.md).

---

## 1. Задача

Сейчас ученик сдаёт задание одним из двух способов:

- короткий/структурированный ответ — `StudentAnswer.user_answer` (до 255 символов) и `StudentAnswer.payload` (JSONB);
- развёрнутый ответ Части 2 — тот же `payload`, но проверка всегда ручная.

Этого не хватает, когда нужно:

- задать учителю вопрос по условию;
- приложить фото рукописного решения, PDF или несколько файлов;
- прислать код, который учитель проверит вручную;
- в будущем — писать и запускать Python прямо на платформе, а учителю видеть, как ученик писал.

Ключевое ограничение: **нельзя смешивать «что за задание» и «что ученик прислал»**. Иначе получится поле `payload`, в котором лежит всё подряд, и его невозможно ни валидировать, ни проверять, ни чистить.

---

## 2. Три слоя

| Слой | Где живёт | Отвечает на вопрос |
|------|-----------|--------------------|
| Конфиг варианта | `test_templates.submission_config` (JSONB) | Какие каналы сдачи включены по умолчанию для всех заданий? |
| Конфиг задания | `tasks.submission_config` (JSONB) | Что задание переопределяет относительно варианта? |
| Артефакты ответа | `student_answers`, `answer_attachments`, `media_assets` | Что именно прислал ученик? |
| Проверка | `reviews`, `review_annotations`, `scoring_config` | Кто и как выставляет балл? |

Настройки наследуются: **умолчания → конфиг варианта → конфиг задания → снимок попытки**. Импортированные задания обычно не имеют своего конфига и полностью наследуют вариант — иначе включать файлы/код в 20–30 заданиях вручную.

Тип ответа (`answer_type`) остаётся **основным виджетом**. Дополнительные каналы — не новый тип ответа, а необязательные поля вокруг него. Исключение — будущий `answer_type = "code"` для заданий, где код и есть ответ (см. §10).

---

## 3. Конфиг варианта и задания: `submission_config`

Два nullable-поля JSONB: `test_templates.submission_config` (настройки по умолчанию для всех заданий варианта) и `tasks.submission_config` (переопределение для конкретного задания). Отдельно от `answer_spec`, потому что `answer_spec` строго валидируется в `app/schemas/answer_spec.py` и описывает виджет, а не каналы сдачи.

Слияние делает `app/services/submission_config.py` **до** нормализации: задание переопределяет только явно указанные ключи секций `comment` / `files` / `code`, остальное наследует. Если `review_policy` задан на уровне задания — он побеждает; иначе наследуется из варианта, а при отсутствии вычисляется из итоговых `files.enabled` / `code.enabled`.

```json
{
  "review_policy": "manual",
  "comment": {
    "enabled": true,
    "required": false,
    "max_length": 2000,
    "prompt": "Что осталось непонятно?"
  },
  "files": {
    "enabled": true,
    "required": false,
    "max_count": 5,
    "max_bytes": 20971520,
    "allowed_types": ["image/*", "application/pdf", "text/plain"],
    "allowed_extensions": [".png", ".jpg", ".jpeg", ".webp", ".pdf", ".txt"]
  },
  "code": {
    "enabled": true,
    "required": false,
    "language": "python",
    "starter_code": "",
    "max_bytes": 131072,
    "mode": "manual"
  }
}
```

Правила:

- в БД у варианта и задания хранится **частичный** конфиг: только явно заданные ключи (`clean_submission_config`). Подстановку умолчаний делает `normalize_submission_config` при вычислении эффективного конфига и при записи снимка попытки;
- все три блока необязательны; отсутствие `submission_config` — поведение как сейчас;
- `comment` не влияет на автопроверку: это пояснение/вопрос, а не ответ;
- `files` и `code` при наличии содержимого попадают в проверку согласно `review_policy`;
- `required: true` означает, что сдача без этого артефакта не принимается (валидация на `POST /submit`);
- `code.mode`: `manual` — только ручная проверка; `auto` — зарезервировано под запуск тестов (§10.3), до реализации трактуется как `manual`.

### 3.1. `review_policy`

| Значение | Поведение |
|----------|-----------|
| `auto` | Автопроверка как обычно. Вложения/код видны учителю, но балл не блокируют. |
| `advisory` | Автобалл выставляется сразу, но сдача попадает в очередь «посмотреть» (фильтр `has_attachments`/`has_code`). |
| `manual` | Ответ получает `pending_review`, балл — только после `POST /reviews/{answer_id}/complete`. **Значение по умолчанию**, если включены `files` или `code`. |

`comment` сам по себе никогда не переводит ответ в `pending_review` — иначе ученик, задавший вопрос, терял бы автобалл.

### 3.2. Снимок конфига на попытке

Задание можно отредактировать, пока ученик ещё пишет. Если учитель выключит файлы, поле исчезнет на середине попытки; если включит — у уже сданной работы поменяются правила.

Рекомендуется таблица-снимок:

```
attempt_task_configs
  attempt_id UUID FK test_attempts ON DELETE CASCADE
  task_id    UUID FK tasks ON DELETE CASCADE
  submission_config JSONB NOT NULL
  created_at TIMESTAMP NOT NULL
  PRIMARY KEY (attempt_id, task_id)
```

Заполняется при `POST /api/v1/attempts/start` для всех заданий варианта уже с учётом наследования (вариант → задание → умолчания). Чтение конфига при сохранении ответа, загрузке файла, авто-завершении и на экране проверки идёт из снимка; при его отсутствии — из живых конфигов варианта и задания (легаси-попытки).

Минимальный вариант без новой таблицы — читать живой конфиг «лояльно»: уже загруженные артефакты не прятать и не удалять. Это допустимо на первом этапе, но снимок лучше сделать сразу: он закрывает и будущие изменения `max_score`/рубрик.

---

## 4. Артефакты ответа

### 4.1. `student_answers`

| Поле | Тип | Назначение |
|------|-----|------------|
| `comment` | `TEXT NULL` | вопрос/пояснение ученика |
| `code` | `TEXT NULL` | исходный код (пока без запуска) |
| `code_language` | `VARCHAR(32) NULL` | `python`, `pascal`, `c++`, … |

`user_answer` и `payload` не трогаем: короткие ответы и структура Части 2 продолжают работать.

Почему код — текстовая колонка, а не файл: его нужно показывать с подсветкой, диффать, искать и сравнивать между попытками. Файл для этого неудобен. Ограничение — `max_bytes` из конфига (по умолчанию 128 КБ), в PostgreSQL такие значения уходят в TOAST и не мешают выборкам.

### 4.2. `answer_attachments`

```
answer_attachments
  id             UUID PK
  answer_id      UUID FK student_answers ON DELETE CASCADE
  media_asset_id UUID FK media_assets ON DELETE RESTRICT
  kind           VARCHAR(16) NOT NULL DEFAULT 'other'  -- solution | screenshot | code | other
  caption        VARCHAR(255) NULL
  sort_order     INT NOT NULL DEFAULT 0
  created_at     TIMESTAMP NOT NULL
  UNIQUE (answer_id, media_asset_id)
  INDEX (answer_id)
```

`TaskFile` переиспользовать нельзя: это вложения **условия**, они принадлежат заданию и видны всем, кому доступен вариант. `answer_attachments` — сдача конкретного ученика, у неё другой жизненный цикл и другие права.

### 4.3. `media_assets`

Дополнить:

| Поле | Тип | Зачем |
|------|-----|-------|
| `answer_id` | `UUID NULL` FK `student_answers` `ON DELETE SET NULL`, index | быстрая проверка доступа «файл принадлежит ответу» |
| `scope` | `VARCHAR(16) NOT NULL DEFAULT 'content'` | `content` (задание/вариант) или `answer` (сдача) |
| `checksum` | `VARCHAR(64) NULL` | sha256, дедупликация и проверка целостности |
| `storage_backend` | `VARCHAR(16) NOT NULL DEFAULT 'local'` | постепенная миграция local → S3 |

`size` сейчас `Integer`; для будущих больших файлов лучше сразу `BigInteger` (20 МБ в лимите, но запас не мешает).

### 4.4. Миграция

Одна миграция (например, `e1f2a3b4c5d6`) после `b4d5e6f7a8b9`:

1. `tasks.submission_config JSONB NULL`;
2. `student_answers.comment/code/code_language`;
3. `media_assets.answer_id/scope/checksum/storage_backend`, `size → BigInteger`;
4. `answer_attachments`;
5. `attempt_task_configs`;
6. индексы: `answer_attachments(answer_id)`, `media_assets(answer_id)`, `media_assets(scope)`.

Обратная совместимость: все новые колонки nullable или с server default, старые данные не требуют бэкфилла.

---

## 5. Жизненный цикл сдачи

```text
start attempt
  -> snapshot submission_config (attempt_task_configs)
  -> ученик пишет ответ (PUT /answers: user_answer + payload + comment + code)
  -> ученик загружает файлы (POST .../attachments)  [можно до и после сохранения ответа]
  -> POST /submit
       -> answer_has_content учитывает comment, code и вложения
       -> review_policy решает: auto / advisory / manual
```

### 5.1. Пустой ответ и сироты

`answer_has_content()` в `app/services/attempt_finalizer.py` сейчас смотрит только на `user_answer`/`payload`. Если его не расширить, при сдаче строка ответа удалится, а `media_assets` останутся без владельца.

Правило после изменений:

- ответ не удаляется, если есть `comment`, `code` или хотя бы одно вложение;
- при удалении `StudentAnswer` каскад удаляет `answer_attachments` (FK), но **объекты в хранилище нужно удалять отдельно** — либо обработчиком, либо периодической очисткой сирот;
- удаление последнего вложения не удаляет ответ сразу: строка исчезнет при следующей сдаче, если других каналов нет.

### 5.2. Черновик и завершённая попытка

- до сдачи файлы можно добавлять и удалять;
- после сдачи — по тем же правилам, что `PUT /answers`: только при `allow_resubmit_part2` и только для Части 2; загрузка файла возвращает ответ в `pending_review` (старая проверка удаляется, как сейчас);
- для `mode = trainer` загрузка файлов разрешена, но решения не показываются (существующие флаги `show_answers`/`show_solution` не меняются).

---

## 6. API

### 6.1. Загрузка вложения учеником

```http
POST /api/v1/attempts/{attempt_id}/answers/{task_id}/attachments
Content-Type: multipart/form-data

file=<binary>
kind=solution
caption=Фото решения
```

Проверки на backend:

1. `attempt.student_id == current_user.id` (иначе 403/404);
2. попытка не завершена, либо разрешён resubmit Части 2;
3. `task_id` входит в вариант попытки;
4. `submission_config.files.enabled` из снимка конфига;
5. количество файлов по заданию не превышает `max_count`;
6. тип/расширение/размер по конфигу и глобальному `MEDIA_MAX_BYTES`;
7. квота ученика (см. §9);
8. MIME проверяется по сигнатуре файла, а не только по заголовку клиента;
9. для изображений вырезается EXIF (геолокация), генерируется превью.

Ответ — метаданные вложения и `url` для скачивания.

```http
DELETE /api/v1/attempts/{attempt_id}/answers/{task_id}/attachments/{attachment_id}
```

Удаляет связь и объект; если ответ остался пустым — строка удаляется при следующей сдаче.

### 6.2. Сохранение ответа

`SubmitAnswerItem` (`app/api/attempts.py`) расширяется:

```python
class SubmitAnswerItem(BaseModel):
    task_id: uuid.UUID
    user_answer: str
    payload: Optional[dict] = None
    comment: Optional[str] = None
    code: Optional[str] = None
    code_language: Optional[str] = None
```

`POST /submit`, `PUT /answers`, `POST /check` (тренажёр) используют один и тот же разбор полей. Валидация `comment.max_length`, `code.max_bytes` и `code_language` — по снимку конфига.

### 6.3. Раздача файлов

`GET /api/v1/media/{media_id}` (`app/api/media.py`) получает новую ветку доступа:

```text
admin                          -> разрешено
author (кто загрузил)          -> разрешено
media.answer_id задан:
    владелец ответа             -> разрешено
    teacher/admin +             -> разрешено
      can_access_student(...) +
      has_subject(task.subject)
иначе variant_id / knowledge    -> как сейчас
```

Другой ученик не получает файл никогда, даже если у него есть попытка по тому же варианту.

Заголовки: `X-Content-Type-Options: nosniff`, `Content-Disposition` с корректным RFC 5987 именем; SVG/HTML/XML — только `attachment`. Для пользовательских файлов желательно отдавать их с отдельного origin (`media.*`), чтобы stored-XSS не доставал до основного приложения.

### 6.4. Очередь проверки

`GET /api/v1/reviews/queue` расширяется, контракт не ломается:

- в `ReviewQueueItem` добавить `has_attachments: bool`, `has_code: bool`, `has_comment: bool`, `waiting_hours: int`;
- фильтры `has_attachments`, `has_code`, `has_comment` (`bool | None`);
- `only_pending=true` по-прежнему означает `status == pending_review`; для `review_policy=advisory` сдачи видны при `only_pending=false` и по флагу;
- фильтрация по флагам — через `EXISTS`/агрегаты с индексами `answer_attachments(answer_id)`, а не через `JOIN`, размножающий строки.

### 6.5. Экран проверки

`GET /api/v1/reviews/{answer_id}`: в `ReviewAnswerInfo` добавить

```python
comment: Optional[str]
code: Optional[str]
code_language: Optional[str]
attachments: list[AttachmentOut]  # id, media_id, filename, content_type, size, kind, caption, url
```

`ReviewAnnotation` уже умеет `field`, `start`, `end`, `quote` — этого достаточно, чтобы комментировать фрагмент кода или текста. Для кода `start`/`end` — смещения символов в `code`; UI переводит их в номера строк. Новую сущность «аннотация к коду» не вводим.

---

## 7. Права доступа

| Действие | Ученик | Учитель | Админ |
|----------|--------|---------|-------|
| Загрузить/удалить вложение своей попытки | да | — | — |
| Видеть свои вложения | да | — | — |
| Видеть вложения ученика | нет | `can_access_student` + `has_subject` | да |
| Проверять сдачу | нет | `can_access_student` + `has_subject` | да |
| Менять `submission_config` | нет | автор задания или админ (как сейчас с заданием) | да |

Проверка доступа к файлу не должна полагаться только на `variant_id`: ученик с попыткой по варианту не должен видеть чужие сдачи. Поэтому `media.answer_id` — обязательный атрибут для студенческих файлов.

---

## 8. Учительский UX

Очередь и экран проверки уже есть (`/dashboard/reviews`), их нужно расширить, а не переписывать.

### 8.1. Очередь

- колонки: ученик, группа, вариант, задание, «ждёт», флаги (файлы / код / вопрос), статус проверки;
- быстрые фильтры: «с файлами», «с кодом», «есть вопрос», «только мои ученики», «ждёт больше 48 часов»;
- сохранённые представления (по группе/назначению) — по желанию;
- счётчик непроверенного в шапке (без push-уведомлений: их в системе нет).

### 8.2. Экран проверки

- слева — условие задания и рубрика (как сейчас);
- по центру — ответ ученика, комментарий-вопрос отдельным блоком, галерея вложений (превью картинок, PDF-viewer, скачивание);
- код — с подсветкой, номерами строк и возможностью выделить фрагмент и повесить аннотацию;
- справа — панель баллов по критериям и журнал замечаний (как сейчас);
- действия: «следующая сдача», «принять без замечаний», шаблоны комментариев (у рубрики уже есть `typical_reasons`).

### 8.3. Карточка ученика

Все непроверенные сдачи ученика по всем назначениям, история и среднее время проверки. Использует существующий `can_access_student`; отдельной модели не требует.

### 8.4. Комментарий: строка или диалог?

Сейчас в документе `comment` — одна строка. Если нужен **ответ учителя**, потребуется `answer_messages` (thread, `author_id`, `read_at`) и отображение в разборе попытки. Это отдельное решение (§14, вопрос 1); до него учитель может писать комментарий в существующем `Review.comment`, но ученик увидит его только при `show_review`.

---

## 9. Хранилище: local → S3

Сейчас `app/services/media_service.py` жёстко пишет в `MEDIA_ROOT` через `Path.write_bytes`, а `media.py` читает файл целиком в память. Для потока студенческих фото этого мало.

### 9.1. Абстракция

```python
class MediaStorage(Protocol):
    async def put(self, key: str, data: bytes, content_type: str) -> None: ...
    async def get(self, key: str) -> bytes: ...
    async def delete(self, key: str) -> None: ...
    def url(self, key: str, expires: int = 300) -> str: ...
```

- `LocalStorage` — текущее поведение, ключ = `storage_path`;
- `S3Storage` — S3-совместимое хранилище: MinIO (self-hosted, хорошо для РФ) или Yandex/Selectel Object Storage.

`media_assets.storage_backend` позволяет читать старые файлы из local, пока новые пишутся в S3.

Ключи: `answers/{answer_id}/{uuid}{ext}`, `tasks/{task_id}/{uuid}{ext}`, `avatars/{user_id}/...`.

### 9.2. Настройки

```text
MEDIA_BACKEND=local|s3
S3_ENDPOINT=https://...
S3_BUCKET=kege-media
S3_ACCESS_KEY=...
S3_SECRET_KEY=...
S3_REGION=...
S3_USE_SSL=true
MEDIA_DAILY_QUOTA_BYTES=...   # на ученика
MEDIA_TOTAL_QUOTA_BYTES=...   # на ученика
```

### 9.3. Обязательные меры

- потоковая загрузка (chunked), а не `await file.read()` целиком;
- проверка сигнатуры файла (magic bytes) в дополнение к MIME и расширению;
- вырезание EXIF и генерация превью для изображений;
- квоты: на файл (`MEDIA_MAX_BYTES`), на задание (`files.max_count`), на ученика в сутки/всего;
- периодическая очистка сирот (объект без `media_assets`/`answer_attachments`) — командой или на старте, фоновой очереди в проекте нет;
- бэкап бакета: без него потерянные фото = потерянные работы;
- антивирус (ClamAV) — по возможности, хотя бы для PDF/архивов.

---

## 10. Код: четыре ступени

### 10.1. Ступень 1 — код как текст

- редактор CodeMirror 6 (легче Monaco, хорошо ложится в Nuxt);
- сохранение в `student_answers.code` / `code_language`;
- проверка вручную в существующем экране;
- лимит размера и подсветка;
- автопроверка не запускается.

Это уже закрывает сценарий «прислать код на проверку» и не требует новой инфраструктуры.

### 10.2. Ступень 2 — запуск

Запуск чужого кода — это отдельный сервис, а не эндпоинт, вызывающий `python`.

```text
web (FastAPI) --enqueue--> code_runs (PostgreSQL SKIP LOCKED или Redis)
                                 |
                                 v
                         runner (отдельный контейнер/VM)
                         nsjail / gVisor / Firecracker
                         --network none, read-only FS, tmpfs
                         limits: CPU 2s, RAM 256MB, pids 64, output 64KB
                                 |
                                 v
                         результат в code_runs
```

Требования:

- **никогда** не запускать в контейнере `web` и не давать runner доступ к БД приложения;
- изоляция уровня ядра: nsjail/gVisor (сильнее Docker-лимитов), при возможности — отдельная VM;
- лимиты по CPU, памяти, процессам, размеру вывода и времени;
- запрет сети, запись только в tmpfs;
- очередь с идемпотентной обработкой и таймаутами;
- `code_runs`: `attempt_id`, `task_id`, `language`, `source_hash`, `status`, `stdout`, `stderr`, `exit_code`, `duration_ms`, `memory_kb`, `created_at`.

Вариант «взять готовое»: self-hosted Judge0. Минус — дополнительный сервис и его обновления; плюс — не пишем песочницу сами. Внешний API не рекомендуется: исходники и данные учеников уходят третьей стороне.

### 10.3. Ступень 3 — автотесты

- таблица `code_tests`: `task_id`, `name`, `stdin`, `expected_stdout`, `is_hidden`, `weight`, `time_limit_ms`;
- стратегия `code_tests` через `@register_strategy` в `app/core/grading.py`;
- `code.mode = "auto"` включает запуск при сдаче; `manual` — только ручная проверка;
- статусы: `correct` / `partial` / `incorrect`; спорные случаи (превышено время, ошибка выполнения) — `pending_review` или 0 баллов по политике задания.

`Task.key` для кода не используется; ключом является набор тестов.

### 10.4. Ступень 4 — запись процесса

Самое дорогое — не алгоритмы, а объём данных и приватность.

```text
редактор -> батч дельт раз в 3–5 с -> append-only JSONL.gz в объектное хранилище
                                   -> снапшот раз в 30–60 с
                                   -> code_sessions (метаданные)
```

- `code_sessions`: `attempt_id`, `task_id`, `started_at`, `ended_at`, `event_count`, `snapshot_key`, `retention_until`;
- события: `insert`, `delete`, `paste`, `focus`, `blur`, `run`, `snapshot`;
- не писать каждое нажатие в PostgreSQL;
- плеер для учителя: воспроизведение, скорость, переход к запускам;
- сигналы: вставка большого фрагмента, потеря фокуса, аномальная скорость, совпадение нормализованного кода между учениками;
- **не обещать** «мы точно знаем, что ученик не списывал» — только сигналы.

Приватность: согласие ученика/родителей, срок хранения (например, 90 дней), отсутствие записи за пределами редактора. Для несовершеннолетних это отдельное юридическое требование, а не техническая деталь.

---

## 11. Бизнес-события

Добавить в `log_event` (см. `docs/business-events.md`):

| Событие | Когда |
|---------|-------|
| `answer_attachment_uploaded` | файл принят |
| `answer_attachment_rejected` | файл отклонён (тип/размер/квота) |
| `answer_attachment_deleted` | файл удалён |
| `answer_comment_saved` | сохранён комментарий-вопрос |
| `code_submitted` | сохранён код |
| `code_run_queued` / `code_run_finished` | запуск кода (после ступени 2) |
| `submission_replay_viewed` | учитель открыл запись процесса (после ступени 4) |

Поля: `attempt_id`, `task_id`, `student_id`, `subject`, `media_id`, `size`, `content_type`, `language`, `status`, `duration_ms`. Без содержимого файлов и кода в логах.

---

## 12. План внедрения

| Этап | Содержание | Оценка |
|------|------------|--------|
| 0 | `submission_config`, миграция, валидация, снимок конфига | 2–3 дня |
| 1 | `comment`, `answer_attachments`, загрузка/удаление/раздача, `answer_has_content`, права | 1–2 недели |
| 2 | Очередь и экран проверки: флаги, фильтры, галерея, код с подсветкой | 1 неделя |
| 3 | Абстракция хранилища, local → S3/MinIO, квоты, превью, EXIF | 1 неделя |
| 4 | Код как текст + CodeMirror, ручная проверка | 1–2 недели |
| 5 | Runner, песочница, `code_runs`, автотесты | 3–6 недель + DevOps |
| 6 | Запись процесса и replay | 2–4 недели |

Этапы 0–4 дают основной продуктовый эффект и не требуют новой инфраструктуры. Этап 5 — отдельный проект с безопасностью, железом и мониторингом.

Порядок можно менять: если файлы нужнее кода, этап 4 уходит после этапа 5.

---

## 13. Риски и ограничения

- **Безопасность загрузок.** SVG/HTML — активное содержимое; отдавать только `attachment`, лучше с отдельного origin, проверять сигнатуры, по возможности сканировать антивирусом.
- **Изоляция кода.** Docker-лимитов недостаточно для враждебного кода; нужен nsjail/gVisor/Firecracker и отдельный хост.
- **Рост хранилища.** Фото решений тяжёлые; без квот и очистки сирот бакет растёт быстрее БД.
- **Персональные данные.** EXIF, согласие на запись процесса, сроки хранения, несовершеннолетние.
- **Редактирование задания.** Без снимка конфига меняются правила уже идущей попытки.
- **Отсутствие фоновой очереди.** KIM-импорт и тяжёлая аналитика уже выполняются в HTTP-запросе; очистку сирот и запуск кода нельзя вешать на `web`.
- **`user_answer` 255 символов.** Не пытаться хранить там код или длинный комментарий.
- **Права.** Не полагаться на `variant_id` для студенческих файлов: нужен `answer_id`.
- **Логи.** Не писать содержимое файлов и кода в бизнес-события.

---

## 14. Открытые вопросы

1. Комментарий ученика — одна строка или диалог с ответом учителя? Если диалог, нужна `answer_messages` и отображение в разборе попытки.
2. Должен ли ученик видеть комментарий учителя к сдаче? Сейчас это закрыто `show_review`; возможно, нужен отдельный флаг `show_teacher_comment`.
3. Кто проверяет: любой учитель с доступом к ученику и предмету (как сейчас) или только автор задания/владелец группы?
4. Срок хранения файлов и записей процесса; квоты на ученика.
5. Где разворачивать runner: отдельная VM, on-prem или облако в РФ.
6. Нужно ли согласие на запись процесса и в какой форме.
7. Вложения к заданию и к ответу не должны дублироваться: условие — `task_files`, сдача — `answer_attachments`.

---

## 15. Связанные файлы и тесты

- `app/models/models.py` — `Task`, `StudentAnswer`, `MediaAsset`, `Review`, `ReviewAnnotation`.
- `app/api/attempts.py` — старт, сохранение, сдача, разбор, `answer_has_content` (в `app/services/attempt_finalizer.py`).
- `app/api/media.py` — загрузка и раздача медиа.
- `app/api/reviews.py` — очередь и экран проверки.
- `app/services/media_service.py` — текущее локальное хранилище.
- `app/core/grading.py` — стратегии проверки, будущий `code_tests`.
- `frontend/app/components/AnswerWidget.vue` — точка подключения панели дополнительных полей.
- `frontend/app/components/TaskForm.vue` — настройка `submission_config`.
- `frontend/app/components/ReviewAnswerView.vue` — отображение вложений и кода.
- `frontend/app/pages/dashboard/reviews/` — очередь и экран проверки.

Тесты после реализации:

- `tests/test_submission_config.py` — валидация конфига и снимка;
- `tests/test_answer_attachments.py` — загрузка, лимиты, удаление, сироты;
- `tests/test_media_access.py` — ученик/учитель/чужой ученик;
- `tests/test_attempts.py` — `answer_has_content`, `review_policy`, сдача с вложениями;
- `tests/test_reviews_queue.py` — флаги и фильтры;
- frontend — тесты рядом с компонентами (`AnswerSubmissionPanel`, `ReviewAnswerView`).
