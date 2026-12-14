# Бизнес-события KEGE Platform

Статус: **актуально для основной ветки `main` (тег `v0.20.0`)**.

Документ описывает структурные бизнес-события, которые backend пишет через `app.core.business_log.log_event`. Эти события предназначены для наблюдаемости продукта и операций: по ним можно понять, что произошло в системе (вход, импорт КИМ, старт/сдача попытки, проверка Части 2), кто и какой объект затронут, и быстро найти проблему в Grafana/Loki.

Связанные документы: [`backend-architecture.md`](backend-architecture.md), [`business-domain.md`](business-domain.md), [`../monitoring/README.md`](../monitoring/README.md), [`../RUNBOOK.md`](../RUNBOOK.md), [`../DEPLOY.md`](../DEPLOY.md).

---

## 1. Зачем нужны бизнес-события

Технические логи отвечают на вопрос «как работал код». Бизнес-события отвечают на вопрос «что произошло с точки зрения продукта»: пользователь вошёл, вариант импортирован, попытка сдана, проверка завершена.

| Задача | Как помогают события |
|--------|----------------------|
| Поддержка и инциденты | Найти конкретный сбой по `event`, `user_id`, `attempt_id`, `kim_number` |
| Аудит действий | Понять, кто изменил предметы учителя, шкалу, рубрику, стимул |
| Продуктовая аналитика | Посчитать сдачи попыток, импорты, проверки, отказы входа |
| Мониторинг качества | Построить панели ошибок/предупреждений по внешним зависимостям и файлам |
| Отладка интеграций | Различить бизнес-отказ (warning) и технический сбой (error) |

Бизнес-события **не заменяют** таблицы БД. Источник истины для доменных данных — PostgreSQL; события — наблюдаемый журнал фактов.

---

## 2. Где определено и как работает

| Компонент | Файл | Роль |
|-----------|------|------|
| API событий | `app/core/business_log.py` | Функция `log_event(event, message, *, level, **fields)` пишет в логгер `app.events` |
| JSON-форматтер | `app/core/logging.py` | `JsonFormatter` превращает запись `logging` в одну JSON-строку |
| Конфиг логирования | `app/core/logging_config.json` | Подключает `JsonFormatter` к root/uvicorn логгерам; используется через `uvicorn --log-config` |
| Вызовы событий | `app/api/*.py`, `app/services/attempt_finalizer.py` | Доменные точки, где фиксируется факт |
| Сбор логов | `monitoring/alloy/config.alloy` | Alloy читает stdout Docker-контейнеров `kege_*`, извлекает `level`, шлёт в Loki |
| Хранилище | `monitoring/loki/loki-config.yml` | Loki хранит логи 7 дней (`retention_period: 168h`) |
| Визуализация | `monitoring/grafana/dashboards/kege-logs.json` | Дашборд «KEGE — логи»; datasource Loki provisioned из `monitoring/grafana/provisioning` |

Поток данных:

```text
log_event(...)
  -> logging.getLogger("app.events")
  -> JsonFormatter (одна JSON-строка в stdout)
  -> Docker container logs
  -> Grafana Alloy (discovery.docker + loki.process)
  -> Loki
  -> Grafana Explore / Dashboard
```

Важно: в `logging_config.json` root-логгер пишет в stdout. Backend запускается uvicorn с `--log-config app/core/logging_config.json` (см. `Dockerfile`, `docker-compose.monitoring.yml`, `docker-compose.prod.yml`), поэтому события попадают в тот же JSON-поток, что и обычные логи приложения.

---

## 3. Формат записи

Каждое событие — одна строка JSON. Базовые поля добавляет `JsonFormatter`, бизнес-поля приходят из `extra={"event": ..., **fields}`.

Пример:

```json
{
  "ts": "2026-10-13T12:00:00.000000+00:00",
  "level": "info",
  "logger": "app.events",
  "message": "попытка сдана",
  "event": "attempt_submitted",
  "attempt_id": "...",
  "student_id": "...",
  "score": 42,
  "max_score": 58
}
```

### 3.1. Базовые поля (есть у всех JSON-логов)

| Поле | Тип | Источник | Описание |
|------|-----|----------|----------|
| `ts` | ISO 8601 string | `JsonFormatter` | Время записи, UTC (`datetime.now(timezone.utc).isoformat()`) |
| `level` | string | `JsonFormatter` | Уровень в нижнем регистре: `info`, `warning`, `error` и т.д. |
| `logger` | string | `logging.LogRecord` | Имя логгера; для бизнес-событий — `app.events` |
| `message` | string | `log_event` | Человекочитаемое описание; если пусто, используется `event` |
| `exc_info` | string | `JsonFormatter` | Текст traceback, если запись логировалась с исключением |

### 3.2. Поля бизнес-события

| Поле | Тип | Обязательность | Описание |
|------|-----|----------------|----------|
| `event` | string | Всегда | Машиночитаемый код события, стабильный идентификатор для фильтров/панелей |
| `username` / `user_id` / `student_id` | string/uuid | По контексту | Кто совершил действие или чей объект затронут |
| `reason` | string | Для отказов/ошибок | Короткая причина: `bad_credentials`, `user_inactive`, `locked`, текст исключения |
| `*_id` | int/uuid string | По контексту | Идентификаторы доменных объектов: `attempt_id`, `assignment_id`, `task_id`, `template_id`, `file_id`, `answer_id` |
| `subject` | string | Для предметных событий | Код предмета (`informatics`, `history`, `social_studies`) |
| `score`, `max_score`, `points` | number | Для проверки/сдачи | Результат оценки |
| Прочие | зависит от события | По событию | См. каталог ниже |

Правила:

- `event` — стабильный код, не локализованный текст; панели и алерты должны опираться на него.
- `message` — для человека, может меняться без миграции дашбордов.
- Дополнительные поля передаются через `**fields` и попадают в JSON как есть (`JsonFormatter` сериализует неизвестные типы через `default=str`).
- Не логируйте секреты: пароли, токены, JWT, содержимое файлов, персональные данные сверх необходимого. Текущие события передают идентификаторы и технические причины, но не пароли.

---

## 4. Уровни событий

| Уровень | Когда использовать | Примеры |
|---------|--------------------|---------|
| `info` | Нормальное успешное действие | `login_success`, `attempt_submitted`, `kim_imported`, `review_completed` |
| `warning` | Ожидаемый отказ или внешняя проблема без падения сервера | `login_failure`, `login_locked`, `media_rejected`, `variant_import_failed`, `file_fetch_failed` (предупреждение) |
| `error` | Технический сбой, требующий внимания | `kim_import_failed` при исключении, `file_fetch_failed` при непредвиденной ошибке |

В Grafana фильтр `level` работает по метке Loki, которую Alloy извлекает из JSON-поля `level` (или из текстовых логов других сервисов).

---

## 5. Каталог событий

Всего в `main` зафиксировано **48** уникальных событий (49 точек вызова `log_event`; одна точка старта попытки пишет либо `attempt_started`, либо `attempt_resumed`).

### 5.1. Аутентификация и пароль

| Event | Уровень | Когда пишется | Ключевые поля | Источник |
|-------|---------|---------------|---------------|----------|
| `login_success` | `info` | вход выполнен | `username`, `user_id`, `roles` | `app\api\auth.py` |
| `login_failure` | `warning` | неудачный вход: неверный логин или пароль | `username`, `reason` | `app\api\auth.py` |
| `login_blocked` | `warning` | вход отклонён: учётная запись деактивирована | `username`, `user_id`, `reason` | `app\api\auth.py` |
| `login_locked` | `warning` | вход заблокирован: слишком много неудачных попыток | `username`, `reason`, `retry_after` | `app\api\auth.py` |
| `password_changed` | `info` | пароль изменён | `username`, `user_id` | `app\api\auth.py` |
| `password_change_failed` | `warning` | смена пароля: неверный текущий пароль | `username`, `user_id`, `reason` | `app\api\auth.py` |

### 5.2. Попытки и проверка ответов ученика

| Event | Уровень | Когда пишется | Ключевые поля | Источник |
|-------|---------|---------------|---------------|----------|
| `attempt_started` | `info` | ученик начал новую попытку | `attempt_id`, `assignment_id`, `test_template_id`, `mode`, `student_id`, `username`, `tasks_total`, `resumed` | `app\api\attempts.py` |
| `attempt_resumed` | `info` | ученик продолжил незавершённую попытку | `attempt_id`, `assignment_id`, `test_template_id`, `mode`, `student_id`, `username`, `tasks_total`, `resumed` | `app\api\attempts.py` |
| `attempt_submitted` | `info` | попытка сдана | `attempt_id`, `assignment_id`, `test_template_id`, `student_id`, `username`, `correct_answers`, `partial_answers`, `total_tasks`, `score`, `max_score` | `app\api\attempts.py` |
| `attempt_auto_submitted` | `info` | попытка завершена по времени окончания | `attempt_id`, `assignment_id`, `test_template_id`, `student_id`, `score`, `reason` | `app\services\attempt_finalizer.py` |
| `answer_checked` | `info` | ответ проверен | `attempt_id`, `task_id`, `task_number`, `status`, `points`, `student_id`, `score` | `app\api\attempts.py` |

### 5.3. Импорт КИМ и внешние файлы

| Event | Уровень | Когда пишется | Ключевые поля | Источник |
|-------|---------|---------------|---------------|----------|
| `kim_imported` | `info` | КИМ импортирован | `kim_number`, `template_id`, `tasks_count`, `already_existed`, `refreshed`, `is_public`, `user_id` | `app\api\tasks.py` |
| `kim_import_failed` | `warning`, `error` | импорт КИМ не удался | `kim_number`, `user_id`, `reason` | `app\api\tasks.py` |
| `file_fetch_failed` | `warning`, `error` | не удалось скачать файл задания | `file_id`, `reason` | `app\api\files.py` |
| `file_archive_failed` | `warning` | не удалось собрать архив варианта | `template_id`, `user_id`, `reason` | `app\api\files.py` |

### 5.4. Конструктор вариантов и заданий

| Event | Уровень | Когда пишется | Ключевые поля | Источник |
|-------|---------|---------------|---------------|----------|
| `variant_created` | `info` | создан вариант вручную | `username`, `template_id`, `subject`, `kind` | `app\api\constructor.py` |
| `variant_published` | `info` | вариант опубликован после заполнения ответов | `username`, `template_id`, `subject`, `tasks_count` | `app\api\constructor.py` |
| `fipi_variant_imported` | `info` | подборка ФИПИ импортирована в вариант | `username`, `template_id`, `subject`, `imported`, `reused`, `drafts` | `app\api\constructor.py` |
| `task_created` | `info` | задание добавлено в вариант | `username`, `template_id`, `task_id`, `subject`, `answer_type`, `exam_number` | `app\api\constructor.py` |
| `variant_imported_json` | `info` | вариант импортирован из JSON | `username`, `template_id`, `subject`, `tasks_count`, `stimuli_count` | `app\api\constructor.py` |
| `variant_import_failed` | `warning` | импорт варианта из JSON не удался | `username`, `subject`, `reason` | `app\api\constructor.py` |
| `variant_duplicated` | `info` | вариант продублирован | `username`, `source_template_id`, `template_id`, `subject`, `tasks_count` | `app\api\constructor.py` |
| `task_duplicated` | `info` | задание продублировано в варианте | `username`, `template_id`, `source_task_id`, `task_id`, `subject` | `app\api\constructor.py` |

### 5.5. База знаний, стимулы и предметы

| Event | Уровень | Когда пишется | Ключевые поля | Источник |
|-------|---------|---------------|---------------|----------|
| `knowledge_task_created` | `info` | задание создано в базе знаний | `username`, `task_id`, `subject`, `answer_type`, `exam_number` | `app\api\knowledge.py` |
| `knowledge_task_updated` | `info` | задание изменено в базе знаний | `username`, `task_id`, `subject`, `stimulus_id` | `app\api\knowledge.py` |
| `knowledge_task_deleted` | `info` | задание удалено из базы знаний | `username`, `task_id`, `subject` | `app\api\knowledge.py` |
| `variant_created_from_kb` | `info` | вариант собран из заданий базы знаний | `username`, `template_id`, `subject`, `tasks_count` | `app\api\knowledge.py` |
| `variant_tasks_added_from_kb` | `info` | в вариант добавлены задания из базы знаний | `username`, `template_id`, `subject`, `tasks_count` | `app\api\knowledge.py` |
| `fipi_knowledge_imported` | `info` | задания ФИПИ импортированы в базу знаний | `username`, `subject`, `theme`, `qkind`, `qid`, `fetched`, `imported`, `reused`, `drafts` | `app\api\knowledge.py` |
| `stimulus_created` | `info` | создано общее условие | `username`, `stimulus_id`, `subject`, `kind` | `app\api\stimuli.py` |
| `stimulus_deleted` | `info` | удалено общее условие | `username`, `stimulus_id`, `subject`, `with_tasks`, `removed_tasks` | `app\api\stimuli.py` |
| `subject_created` | `info` | создан новый предмет | `username`, `subject`, `copied_from`, `tasks_count` | `app\api\subjects.py` |
| `subject_task_max_updated` | `info` | изменён максимум баллов за задание | `username`, `subject`, `exam_number`, `max_score` | `app\api\subjects.py` |
| `subject_task_max_reset` | `info` | сброшен максимум баллов за задание | `username`, `subject`, `exam_number` | `app\api\subjects.py` |
| `teacher_subjects_changed` | `info` | изменён набор предметов учителя | `username`, `target_username`, `subjects` | `app\api\users.py` |

### 5.6. Медиа и вложения задач

| Event | Уровень | Когда пишется | Ключевые поля | Источник |
|-------|---------|---------------|---------------|----------|
| `media_uploaded` | `info` | медиафайл загружен | `username`, `media_id`, `subject`, `variant_id`, `size`, `content_type` | `app\api\media.py` |
| `media_rejected` | `warning` | файл медиа отклонён | `username`, `file_name`, `reason` | `app\api\media.py` |
| `task_attachment_uploaded` | `info` | к заданию прикреплён файл | `username`, `task_id`, `file_id`, `file_name`, `size` | `app\api\tasks.py` |
| `task_attachment_deleted` | `info` | файл задания удалён | `username`, `task_id`, `file_id` | `app\api\tasks.py` |
| `answer_attachment_uploaded` | `info` | ученик приложил файл к ответу | `attempt_id`, `task_id`, `answer_id`, `attachment_id`, `size`, `content_type`, `student_id` | `app\api\answer_attachments.py` |
| `answer_attachment_deleted` | `info` | ученик удалил вложение ответа | `attempt_id`, `task_id`, `attachment_id`, `student_id` | `app\api\answer_attachments.py` |

### 5.7. Проверка Части 2, рубрики, шкалы

| Event | Уровень | Когда пишется | Ключевые поля | Источник |
|-------|---------|---------------|---------------|----------|
| `rubric_saved` | `info` | рубрика задания сохранена | `task_id`, `subject`, `exam_number`, `criteria_count`, `total_points`, `user_id` | `app\api\rubrics.py` |
| `score_scale_updated` | `info` | шкала перевода обновлена | `subject`, `year`, `rows`, `max_primary_score`, `username` | `app\api\score_scales.py` |
| `review_started` | `info` | проверка ответа начата | `answer_id`, `attempt_id`, `user_id` | `app\api\reviews.py` |
| `review_completed` | `info` | проверка ответа завершена | `answer_id`, `attempt_id`, `student_id`, `subject`, `exam_number`, `score`, `max_score`, `annotations`, `user_id` | `app\api\reviews.py` |
| `review_reopened` | `info` | проверка ответа открыта заново | `answer_id`, `attempt_id`, `student_id`, `reopen_count`, `user_id` | `app\api\reviews.py` |
| `annotation_added` | `info` | добавлено замечание к ответу | `answer_id`, `criterion_id`, `points_delta`, `field`, `user_id` | `app\api\reviews.py` |
| `annotation_updated` | `info` | изменено замечание до завершения проверки | `answer_id`, `annotation_id`, `points_delta`, `field`, `user_id` | `app\api\reviews.py` |
| `annotation_deleted` | `info` | удалено замечание до завершения проверки | `answer_id`, `annotation_id`, `user_id` | `app\api\reviews.py` |
| `review_mismatch_confirmed` | `info` | преподаватель подтвердил расхождение журнала и баллов | `answer_id`, `total_score`, `user_id` | `app\api\reviews.py` |

Каждое перечисленное действие также сохраняется в неизменяемой таблице
`review_events`; историю можно получить через staff API проверки.

### 5.8. Профиль ученика

| Event | Уровень | Когда пишется | Ключевые поля | Источник |
|-------|---------|---------------|---------------|----------|
| `student_profile_updated` | `info` | обновлён профиль ученика | `username`, `student_username`, `category`, `payment_type` | `app\api\student_profiles.py` |

---

## 6. Как читать в Grafana

### 6.1. Где смотреть

| Среда | Как запустить | Grafana | Loki |
|-------|---------------|---------|------|
| Локальная dev | `docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up -d` | `http://localhost:${GRAFANA_PORT:-3001}` (`admin`/`admin` по умолчанию) | `http://localhost:${LOKI_PORT:-3100}` |
| Продакшн | `docker-compose.prod.yml` (сервисы `loki`, `grafana`, `alloy`) | порт `GRAFANA_PORT`, пароль `GRAFANA_ADMIN_PASSWORD` | внутри docker-сети |

В Grafana открыт datasource **Loki** (`uid: loki`, provisioned из `monitoring/grafana/provisioning/datasources/loki.yml`). Дашборды подхватываются из `monitoring/grafana/dashboards/`.

### 6.2. Дашборд «KEGE — логи»

Файл: `monitoring/grafana/dashboards/kege-logs.json` (uid `kege-logs`).

Переменные:

| Переменная | Источник | Назначение |
|------------|----------|------------|
| `service` | `label_values(service)` | Фильтр по сервису: `backend`, `postgres`, `frontend`, сервисы мониторинга |
| `level` | `label_values(level)` | Фильтр по уровню |

Панели:

| Панель | Тип | Что показывает |
|--------|-----|----------------|
| Ошибки за 1 час | stat | `count_over_time` для `error/fatal/panic/crit/alert/emerg` |
| Предупреждения за 1 час | stat | `count_over_time` для `warn/warning` |
| Ошибки по сервисам | timeseries | Ошибки по сервисам во времени |
| Ошибки и предупреждения | logs | Поток ошибок и предупреждений |
| Все логи | logs | Все логи выбранных service/level |

Бизнес-события видны в логовых панелях как JSON со строками `"logger":"app.events"` и `"event":"..."`. Для точечной выборки удобнее Explore и LogQL.

### 6.3. LogQL: полезные запросы

Откройте **Explore → Loki** и выполните запросы.

```logql
# Все бизнес-события backend
{service="backend"} | json | logger="app.events"
```

```logql
# Конкретное событие
{service="backend"} | json | event="attempt_submitted"
```

```logql
# Сдачи попыток по времени
sum(count_over_time({service="backend"} | json | event="attempt_submitted" [$__auto]))
```

```logql
# Неудачные входы / блокировки / лимиты
{service="backend"} | json | event=~"login_failure|login_blocked|login_locked"
```

```logql
# Импорт КИМ: успехи и ошибки
{service="backend"} | json | event=~"kim_imported|kim_import_failed"
```

```logql
# Проблемы с файлами/медиа
{service="backend"} | json | event=~"file_fetch_failed|file_archive_failed|media_rejected"
```

```logql
# Проверка Части 2
{service="backend"} | json | event=~"review_started|review_completed|review_reopened|annotation_added"
```

```logql
# Ошибки backend
{service="backend"} | json | level="error"
```

```logql
# События конкретного пользователя (подставьте значение)
{service="backend"} | json | logger="app.events" | username="teacher1"
```

```logql
# События по попытке
{service="backend"} | json | logger="app.events" | attempt_id="<uuid>"
```

Советы:

- После `| json` поля из JSON становятся доступными для фильтрации и форматирования.
- Для меток с высокой кардинальностью (`user_id`, `attempt_id`) фильтруйте после `| json`, а не как label selector.
- Используйте `[$__auto]` в дашбордах Grafana; в Explore можно задать явный интервал, например `[5m]`.
- Если событие не видно, проверьте выбранные переменные `service`/`level` и диапазон времени.

### 6.4. Что важно знать про labels

Alloy выставляет Loki-labels из контейнерных метаданных и из поля `level`:

| Label | Откуда берётся | Пример |
|-------|----------------|--------|
| `container` | имя Docker-контейнера | `kege_web` |
| `service` | compose service, преобразованный Alloy | `backend`, `postgres`, `frontend`, `loki`, ... |
| `level` | JSON `level` или regex из текстовых логов | `info`, `warning`, `error` |

Поля `event`, `username`, `attempt_id` и др. **не являются labels**; они остаются в JSON-строке лога и фильтруются через `| json | ...`.

---

## 7. Как добавить новое событие

1. Выберите стабильный код `event`: `snake_case`, глагол/факт в прошедшем или понятном состоянии (`variant_created`, `login_failed`-стиль уже используется как `login_failure` — придерживайтесь существующего стиля рядом).
2. Определите уровень: обычный успех — `info`, ожидаемый отказ — `warning`, неожиданный сбой — `error`.
3. Вызовите `log_event(...)` в месте, где факт уже состоялся или надёжно диагностирован:

```python
from app.core.business_log import log_event

log_event(
    "variant_archived",
    "вариант архивирован",
    variant_id=variant.id,
    user_id=str(current_user.id),
    subject=variant.subject,
)
```

4. Передавайте только нужные поля; не включайте секреты и большие payload'ы.
5. Добавьте/обновите тест, если событие важно для поведения (обычно через caplog/перехват логгера `app.events`).
6. Обновите этот документ и при необходимости `monitoring/README.md` / дашборд Grafana.

Чеклист полей:

| Ситуация | Рекомендуемые поля |
|----------|--------------------|
| Действие пользователя | `user_id` или `username`, объект действия |
| Действие над учеником | `student_id`, объект, инициатор |
| Ошибка внешнего сервиса | `reason`, идентификатор запроса/объекта |
| Проверка/оценка | `score`, `max_score`/`points`, `attempt_id`/`answer_id` |
| Предметные сущности | `subject`, `exam_number`, `template_id`/`task_id` |

---

## 8. Диагностика

| Симптом | Что проверить |
|---------|---------------|
| События не видны в Grafana | Контейнеры `kege_loki`, `kege_grafana`, `kege_alloy` запущены; `docker logs kege_alloy`; `curl http://localhost:3100/ready` |
| Нет `event` в логах | Вызов идёт через `log_event`/`logger` с `extra={"event": ...}`; backend запущен с `--log-config app/core/logging_config.json` |
| `level` не фильтруется | Alloy stage.json извлекает `level`; проверьте, что запись — валидный JSON со строковым `level` |
| Нет логов frontend | Проверьте `frontend/server/middleware/log.ts` и метки `service=frontend` |
| Слишком много логов | Не включайте `SQL_ECHO` без необходимости; не логируйте тело запросов/файлов |
| Дубли событий | Проверьте ретраи/повторные вызовы на уровне кода; идемпотентные API могут логировать факт повторной сдачи/старта отдельно |

Полезные команды:

```powershell
docker ps --filter name=kege_
docker logs kege_alloy --tail 200
docker logs kege_web --tail 200
curl http://localhost:3100/ready
```

---

## 9. Ограничения и договорённости

- События пишутся в stdout и зависят от доставки логов в Loki; это не транзакционный audit-log в БД.
- Retention Loki по умолчанию 7 дней; для долгого аудита нужен отдельный контур хранения/выгрузки.
- Набор полей у событий не зафиксирован схемой на уровне БД; при изменении полей обновляйте дашборды и документацию.
- `monitoring/README.md` содержит оперативный список событий; этот документ является более подробным каталогом для BA/SA/разработчиков.
- Кабинет репетитора и публичный отчёт находятся в ветке `tutor-cabinet-phase-1` и не являются частью `main`; при их интеграции каталог событий нужно расширить.
