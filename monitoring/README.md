# Мониторинг логов: Loki + Grafana + Alloy

Стек для сбора и просмотра логов проекта KEGE. Все три компонента — официальные
образы Grafana Labs, конфигурация провижинится из этого каталога (файлы на диске,
никакой ручной настройки в UI).

## Как это устроено

```
kege_* (web, db, frontend, nginx, grafana,
        loki, prometheus, exporters, …)
        └─ stdout → Alloy ──┬─ Loki (хранение, 7 дней)
                             └─ Grafana (UI, дашборды)
```

- **Alloy** находит контейнеры проекта через Docker-сокет (`/var/run/docker.sock`)
  и сохраняет **все** контейнеры с префиксом `kege_*`: приложение (`kege_web`,
  `kege_db`, `kege_frontend`), а также `nginx`, `grafana`, `loki`, `alloy`,
  `prometheus`, `node-exporter`, `cadvisor`, `postgres-exporter`,
  `nginx-exporter`, `db_backup`. Метка `container` — имя контейнера, метка
  `service` — имя compose-сервиса (`web` → `backend`, `db` → `postgres`,
  `frontend` → `frontend`, остальные — как есть).
- **Loki** хранит логи 7 дней (`retention_period: 168h`), данные — в томе
  `kege_*_loki_data`.
- **Grafana** читает Loki как источник данных и показывает дашборд, который
  автоматически подхватывается из `grafana/dashboards/`.

### Откуда берётся `level`

`level` — главная метка (по ней в Grafana строятся фильтры «только error» и т.п.).
Alloy извлекает её по-разному для разных сервисов:

| Сервис | Формат логов | Как появляется `level` |
|--------|--------------|------------------------|
| backend (`kege_web`) | JSON | `app/core/logging.py` пишет `{"ts","level","logger","message",…}`; включается флагом uvicorn `--log-config app/core/logging_config.json` |
| frontend (`kege_frontend`) | JSON | `frontend/server/middleware/log.ts` — одна строка на запрос, `level` из HTTP-кода (5xx → `error`, 4xx → `warn`) |
| postgres (`kege_db`) | текст | Alloy вытаскивает `LOG`/`WARNING`/`ERROR`… регэкспом, затем приводит к нижнему регистру |
| nginx и сервисы мониторинга (`kege_nginx`, `kege_grafana`, `kege_loki`, `kege_prometheus`, exporters) | JSON / текст | `level` извлекается, если он есть в строке (JSON-поле или известный формат); иначе метка не ставится |

Для строк без явного уровня (не JSON и не подходящий текст) метка `level` просто
не ставится — такие логи видны при уровне `All`.

## Запуск локально (dev)

Надстройка над `docker-compose.yml` (из корня репозитория):

```powershell
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up -d
```

Что происходит: к dev-стеку (БД + backend) добавляются Loki, Grafana и Alloy, а
backend перезапускается со структурированными JSON-логами
(`--log-config app/core/logging_config.json`). SQL-логи в этом режиме по умолчанию
выключены, чтобы не забивать Loki; включить:

```powershell
$env:SQL_ECHO='true'
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up -d
```

Адреса:

| Сервис  | Адрес                     | Учётка            |
|---------|---------------------------|-------------------|
| Grafana | http://localhost:3001     | `admin` / `admin` |
| Loki    | http://localhost:3100     | без авторизации   |

Остановка (данные мониторинга в отдельных томах, dev-БД не трогается):

```powershell
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml down
```

## Просмотр логов

Откройте Grafana → дашборд **KEGE — логи** (папка `KEGE`). Вверху страницы —
переменные `service` (backend / postgres / frontend / nginx / grafana / loki /
prometheus / exporters …) и `level` (info / warning / error …) — общие панели
фильтруются по ним.

Отдельных панелей для бизнес-событий нет: в логовых панелях они выглядят как
JSON со строками `"logger":"app.events"` и `"event":"..."`. Для точечной выборки
удобнее Explore → Loki и LogQL (примеры ниже).

### Бизнес-события

Кроме технических логов backend пишет **события** — короткие записи с полем
`event` (см. `app/core/business_log.py`). По этому полю можно фильтровать и
считать метрики в LogQL; остальные поля события (`username`, `kim_number`,
`score` …) лежат рядом в JSON. Вызовы событий — в `app/api/*.py`.

| `event` | Уровень | Когда пишется |
|---------|---------|----------------|
| `login_success` | info | успешный вход |
| `login_failure` | warning | неверный логин или пароль |
| `login_blocked` | warning | вход в деактивированную учётную запись |
| `password_changed` | info | пароль изменён |
| `password_change_failed` | warning | неверный текущий пароль |
| `kim_imported` | info | КИМ импортирован с kompege.ru |
| `kim_import_failed` | warning / error | импорт КИМ не удался (сбой API — error) |
| `attempt_started` | info | ученик начал прохождение |
| `attempt_resumed` | info | ученик продолжил незавершённую попытку |
| `attempt_submitted` | info | попытка сдана (есть `score`, `max_score`) |
| `answer_checked` | info | ответ проверен в режиме тренажёра |
| `file_fetch_failed` | warning / error | не удалось скачать файл задания |
| `file_archive_failed` | warning | не удалось собрать архив варианта |
| `teacher_subjects_changed` | info | администратор изменил набор предметов учителя |
| `variant_created` | info | вариант создан вручную в конструкторе |
| `task_created` | info | задание добавлено в вариант |
| `variant_imported_json` | info | вариант импортирован из JSON (`kege-variant/1`) |
| `variant_import_failed` | warning | импорт варианта из JSON не удался |
| `variant_duplicated` | info | вариант продублирован вместе с заданиями |
| `task_duplicated` | info | задание продублировано внутри варианта |
| `stimulus_created` | info | создано общее условие (stimulus) |
| `stimulus_deleted` | info | удалено общее условие |
| `media_uploaded` | info | медиафайл загружен в собственное хранилище |
| `media_rejected` | warning | файл медиа отклонён (тип/размер) |
| `rubric_saved` | info | рубрика задания Части 2 сохранена (есть `criteria_count`, `total_points`) |
| `score_scale_updated` | info | шкала перевода первичного балла обновлена (есть `subject`, `rows`) |
| `review_started` | info | преподаватель начал проверку развёрнутого ответа |
| `review_completed` | info | проверка завершена (есть `score`, `max_score`, `annotations`) |
| `review_reopened` | info | завершённая проверка открыта заново (есть `reopen_count`) |
| `annotation_added` | info | добавлено замечание в журнал снятых баллов |

Список оперативный и неполный: полный каталог событий с полями — в
[`../docs/business-events.md`](../docs/business-events.md).

Полезные запросы LogQL (Explore → datasource **Loki**):

```logql
# только ошибки backend
{service="backend"} | json | level="error"

# медленные HTTP-запросы фронтенда
{service="frontend"} | json | duration_ms > 1000

# поиск по тексту
{service=~"backend|frontend"} |= "Traceback"

# неудачные входы (и другие события авторизации)
{service="backend"} | json | event=~"login_failure|login_blocked"

# импорт КИМ: успехи и ошибки
{service="backend"} | json | event=~"kim_imported|kim_import_failed"

# конструктор и медиа (Этапы 1–2)
{service="backend"} | json | event=~"variant_created|task_created|variant_imported_json|variant_import_failed|variant_duplicated|task_duplicated"
{service="backend"} | json | event=~"media_uploaded|media_rejected"

# рубрики Части 2 (Этап 3)
{service="backend"} | json | event="rubric_saved"

# шкала перевода (Этап 5)
{service="backend"} | json | event="score_scale_updated"

# проверка Части 2 (Этап 4)
{service="backend"} | json | event=~"review_started|review_completed|review_reopened|annotation_added"

# сколько было сдач попыток (график по времени)
sum(count_over_time({service="backend"} | json | event="attempt_submitted" [$__auto]))
```

## Продакшн

В проде весь стек самодостаточен в `docker-compose.prod.yml` (сервисы `loki`,
`grafana`, `alloy`, а также `prometheus` и `cadvisor` для метрик контейнеров и
сервера). Пароль Grafana задаётся переменной
`GRAFANA_ADMIN_PASSWORD` в `.env`, порт — `GRAFANA_PORT` (по умолчанию 3001).
Команды деплоя — в [`../DEPLOY.md`](../DEPLOY.md).

## Структура каталога

| Файл | Назначение |
|------|------------|
| `alloy/config.alloy` | сбор stdout контейнеров `kege_*`, извлечение `level`, отправка в Loki |
| `loki/loki-config.yml` | хранилище Loki, retention 7 дней, без анонимной статистики |
| `grafana/provisioning/datasources/loki.yml` | источник данных Loki (uid `loki`) |
| `grafana/provisioning/dashboards/dashboards.yml` | автозагрузка дашбордов из каталога |
| `grafana/dashboards/kege-logs.json` | сам дашборд «KEGE — логи» |

## Если логи не появляются

1. Проверьте, что контейнеры запущены и их имена начинаются с `kege_`
   (`docker ps`) — Alloy берёт только их.
2. Логи самого Alloy: `docker logs kege_alloy` — ошибки подключения к Loki или
   Docker-сокету видны там.
3. Health Loki: `curl http://localhost:3100/ready`.
4. В Grafana убедитесь, что выбраны «все» значения переменных `service`/`level` —
   иначе фильтр может скрывать записи.
