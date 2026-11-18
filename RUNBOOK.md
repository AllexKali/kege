# RUNBOOK: пересборка, запуск и остановка

Краткий справочник по контейнерам KEGE. Все команды — из корня репозитория
(`C:\Users\...\Documents\my\kege`) в PowerShell. Нужен запущенный Docker Desktop.

## 1. Что где живёт

| Что | Адрес | Как запускается |
|-----|-------|-----------------|
| Frontend (Nuxt, SPA) | http://localhost:3000 | контейнер `kege_frontend` (профиль `frontend`) или `npm run dev` на хосте |
| Backend (FastAPI) | http://localhost:8000 | контейнер `kege_web` |
| Swagger | http://localhost:8000/docs | — |
| PostgreSQL | localhost:5432 | контейнер `kege_db` |
| Grafana (логи) | http://localhost:3001 | `docker-compose.monitoring.yml` |
| Loki API | http://localhost:3100 | `docker-compose.monitoring.yml` |
| Prod-стек (nginx, HTTPS) | https://\<SERVER_NAME\> | `docker-compose.prod.yml` |

Логин администратора после `seed.py`: `admin` / `admin123`.

Имя compose-проекта — `kege`, поэтому контейнеры и тома называются
`kege_*` / `kege_kege_*`.

---

## 2. Пересборка образов (dev)

Образы: `kege-web` (backend) и `kege-frontend` (собранный Nuxt).

```powershell
# Пересобрать всё, что вообще собирается (backend + frontend)
docker compose --profile frontend build

# Только backend (после изменения requirements.txt или Dockerfile)
docker compose build web

# Только frontend (после любого изменения кода в frontend/)
docker compose --profile frontend build frontend

# Пересборка без кэша (если «изменения не применились»)
docker compose --profile frontend build --no-cache

# Заодно подтянуть свежие базовые образы (python/node/postgres)
docker compose --profile frontend build --pull
```

> `--profile frontend` обязателен: сервис `frontend` объявлен под профилем и без
> него в сборку не попадает.

**Когда пересборка обязательна**

- **frontend** — всегда после правок в `frontend/`: код компилируется в образ
  (`npm run build`), исходники в контейнер не монтируются. Сюда же относится
  обновление версий TinyMCE и KaTeX (`frontend/package.json`) — их файлы
  копируются в образ скриптами `frontend/scripts/copy-tinymce.mjs` и
  `frontend/scripts/copy-katex.mjs`.
- **backend** — только если менялись `requirements*.txt`, `Dockerfile` или
  системные зависимости. Python-код смонтирован (`./app` → `/app/app`) и
  подхватывается `uvicorn --reload` без пересборки.

---

## 3. Запуск, остановка, перезапуск (dev)

```powershell
# Поднять backend + БД (без фронтенда)
docker compose up -d

# Поднять всё, включая собранный фронтенд на :3000
docker compose --profile frontend up -d

# Собрать и сразу запустить (одной командой)
docker compose --profile frontend up -d --build

# Статус
docker compose --profile frontend ps

# Перезапустить (без пересборки)
docker compose --profile frontend restart web frontend

# Остановить (контейнеры остаются, данные в томах сохраняются)
docker compose --profile frontend stop

# Снова запустить остановленное
docker compose --profile frontend start

# Остановить и удалить контейнеры + сеть (тома с данными остаются)
docker compose --profile frontend down

# УДАЛИТЬ и контейнеры, и тома (БД и медиафайлы пропадут!)
docker compose --profile frontend down -v
```

Отдельные сервисы:

```powershell
docker compose stop web            # только backend
docker compose start web           # поднять обратно
docker compose restart frontend    # только фронтенд
```

> Везде, где нужно **действие** над фронтендом (`up`, `build`, `stop`, `down`,
> `restart`, `start`), указывайте `--profile frontend` — иначе compose его не
> видит. `ps`, `logs` и `exec` работают и без профиля, потому что контейнер уже
> создан.

---

## 4. Логи

```powershell
docker compose --profile frontend logs -f web        # backend
docker compose --profile frontend logs -f frontend   # frontend
docker compose --profile frontend logs -f db         # PostgreSQL
docker compose --profile frontend logs --tail 100 web
```

Мониторинг (Loki + Grafana + Alloy) — отдельный файл-надстройка:

```powershell
# Запуск вместе с логированием
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up -d

# Остановка
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml down

# Дашборд «KEGE — логи»: http://localhost:3001  (admin / admin)
```

Если мониторинг уже запущен, обычный `docker compose down` выдаст
предупреждение «Found orphan containers» — это нормально, контейнеры
`kege_loki/kege_grafana/kege_alloy` просто не входят в базовый файл.

---

## 5. Полный цикл «пересобрать всё и запустить» (dev)

```powershell
# 0. Освободить порт 3000, если там висит npm run dev
Get-NetTCPConnection -LocalPort 3000 -State Listen -ErrorAction SilentlyContinue |
  ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }

# 1. Пересобрать образы и запустить
docker compose --profile frontend up -d --build

# 2. Проверить
docker compose --profile frontend ps
Invoke-WebRequest http://localhost:3000/ -UseBasicParsing | Select-Object StatusCode
Invoke-WebRequest http://localhost:8000/docs -UseBasicParsing | Select-Object StatusCode

# 3. Роли и админ — только при первом запуске или после сброса БД
docker compose exec -T web python seed.py
```

Готово: фронт на http://localhost:3000 (собранный образ), API на :8000.

### Frontend на хосте вместо контейнера

Для разработки фронтенда удобнее dev-сервер с HMR:

```powershell
docker compose stop frontend     # освободить :3000
cd frontend
npm install                      # один раз
npm run dev                      # http://localhost:3000
```

Обратно на контейнер: `Ctrl+C`, затем `docker compose --profile frontend up -d`.

> Два фронтенда на :3000 одновременно не уживутся. Если порт занят, поменяйте
> `FRONTEND_PORT` (например, `$env:FRONTEND_PORT=3002`) перед `up -d`, но тогда
> браузер должен ходить на :3002, а `NUXT_PUBLIC_API_BASE` оставить :8000.

---

## 6. Production-стек (`docker-compose.prod.yml`)

Отдельный самодостаточный файл: БД + backend + frontend + nginx (HTTPS) +
бэкапы + мониторинг. Исходники в контейнеры **не** монтируются — работает
только то, что вшито в образы.

```powershell
# 1. Один раз: конфигурация
Copy-Item .env.prod.example .env
#    заполнить в .env: POSTGRES_PASSWORD, SECRET_KEY, GRAFANA_ADMIN_PASSWORD,
#    NUXT_PUBLIC_API_BASE=https://<SERVER_NAME>, SERVER_NAME, CORS_ORIGINS

# 2. Собрать и запустить
docker compose -f docker-compose.prod.yml up -d --build

# 3. Статус и логи
docker compose -f docker-compose.prod.yml ps
docker compose -f docker-compose.prod.yml logs -f web

# 4. Остановить / удалить контейнеры (данные сохраняются)
docker compose -f docker-compose.prod.yml stop
docker compose -f docker-compose.prod.yml down
```

Обновление после изменения кода:

```powershell
docker compose -f docker-compose.prod.yml build web frontend
docker compose -f docker-compose.prod.yml up -d
```

Порты prod-стека (меняются в `.env`): `HTTP_PORT=80`, `HTTPS_PORT=443`,
`BACKEND_PORT=8000` и `FRONTEND_PORT=3000` (только на 127.0.0.1),
`GRAFANA_PORT=3001`. Наружу смотрит только nginx.

> nginx и prod-стек используют **те же имена контейнеров** (`kege_db`,
> `kege_web`, `kege_frontend`), что и dev. Перед запуском одного стека
> остановите другой.

---

## 7. Частые проблемы

| Симптом | Причина / решение |
|---------|-------------------|
| `port is already allocated` на 3000 | на хосте запущен `npm run dev`. Остановить его (см. п. 5) или сменить `FRONTEND_PORT`. |
| Изменения во фронтенде не видны | образ не пересобран: `docker compose --profile frontend build frontend` + `up -d`. |
| Изменения в backend не видны | проверьте, что контейнер `kege_web` перезапустился (`--reload` в dev); изменения зависимостей требуют `build web`. |
| `401 Unauthorized` на API | нужен вход (JWT в localStorage) или истёк токен — войдите заново. |
| `Found orphan containers` | запущен мониторинг отдельным файлом; безвредно. |
| Нужно чистые данные БД | `docker compose --profile frontend down -v`, затем `up -d` и `seed.py`. |
| `frontend` не найден в команде | забыли `--profile frontend`. |
| Контейнеры с именами вида `charming_bose`, `happy_einstein` | Docker сам придумывает имя, когда контейнер запускают без `--name` (например, кнопкой Run в Docker Desktop). Обычно это неудачные разовые запуски: падают, например, с `SECRET_KEY Field required`. Безвредны, удаляются `docker rm <имя>`. |
| После переключения `npm run dev` → контейнер в старой вкладке сыплются ошибки | Вкладка была загружена dev-сервером и продолжает стучаться в Vite HMR и `/_nuxt/builds/meta/dev.json` (у собранного фронтенда таких путей нет): `404`, `[NUXT_E5002] Could not fetch the app manifest`, `[vite] SendBeforeConnectError`. Достаточно перезагрузить вкладку (`Ctrl+Shift+R`) или закрыть её. |
| Ошибка прав доступа к `docker.sock` (Alloy) | Docker Desktop → Settings → Resources → File sharing / перезапустить Docker. |

---

## 8. Где хранятся данные

| Том | Что внутри | Удаляется через |
|-----|-----------|-----------------|
| `kege_kege_pgdata` | база PostgreSQL | `down -v` |
| `kege_kege_media` | загруженные медиафайлы заданий | `down -v` |
| `kege_kege_mon_loki_data` | логи Loki (dev-мониторинг) | `down -v` с monitoring-файлом |
| `kege_kege_mon_grafana_data` | дашборды/настройки Grafana (dev) | то же |
| `./backups` (bind-mount) | дампы БД и медиа (prod) | вручную |

---

## 9. Полезные команды

```powershell
# Роли и администратор
docker compose exec -T web python seed.py

# Тесты backend (в контейнере)
docker compose exec -T web python -m pytest -q

# Импорт задания с kompege.ru
docker compose exec -T web python import_kim_manual.py 25221507

# Зайти внутрь контейнера
docker compose exec web sh
docker compose exec frontend sh

# Проверить, что TinyMCE отдаётся своим сервером (не CDN)
Invoke-WebRequest http://localhost:3000/tinymce/tinymce.min.js -UseBasicParsing |
  Select-Object StatusCode, @{n='Type';e={$_.Headers['Content-Type']}}

# Проверить стили KaTeX для редактора формул
Invoke-WebRequest http://localhost:3000/katex/katex.min.css -UseBasicParsing |
  Select-Object StatusCode, @{n='Type';e={$_.Headers['Content-Type']}}

# Полная очистка проекта (ОПАСНО: удалит образы и тома)
docker compose --profile frontend down -v --rmi local
```

---

## 10. Диагностика «Соединение сброшено» (NS_ERROR_NET_RESET)

`NS_ERROR_NET_RESET` — код Firefox: TCP-соединение с сервером оборвано (RST),
а не ответ с ошибкой. Такой обрыв **не обязан** попадать в логи: если запрос
не дошёл до nginx, в access-логе не будет даже строки, а в Grafana не будет
`error`/`5xx`. Поэтому «в Grafana чисто» ≠ «сбоя не было».

Что смотреть по порядку:

1. **Access-лог nginx в Loki** (Explorer → `{service="nginx"} | json`):
   - `status = 499` — клиент (или сеть) оборвал запрос уже после отправки;
   - `status >= 500` — ошибка nginx/upstream;
   - запроса нет в логе при жалобе ученика — обрыв до nginx (сеть, NAT,
     провайдер, балансировщик) либо клиент не отправил запрос.
2. **Дашборд «KEGE — HTTP запросы и задержки»**:
   - «Ошибки nginx и обрывы запросов»;
   - «NGINX: отклонённые соединения (accepted − handled)» — если больше
     нуля, nginx не успевал принимать соединения (лимит `worker_connections`).
3. **Дашборд «KEGE — сервер и контейнеры»**:
   - «Память сервера (%)», «OOM-события контейнеров за 24 часа», «Swap» —
     OOM-killer убивает процесс без записи в лог приложения, соединения
     рвутся;
   - «Перезапуски контейнеров за 24 часа» — рестарт nginx/web тоже рвёт
     активные соединения.

Команды на сервере (только чтение):

```bash
# были ли OOM/рестарты контейнеров
docker inspect -f '{{.Name}} restarts={{.RestartCount}} oom={{.State.OOMKilled}}' $(docker ps -aq -f name=kege_)

# следы OOM-killer в ядре
sudo dmesg -T | grep -iE 'out of memory|killed process|oom' | tail -n 20

# память и swap
free -m

# ошибки nginx за последний час
docker compose -f docker-compose.prod.yml logs --since 1h nginx | grep -Ei 'error|crit|emerg|worker_connections' || true
```

Что уже сделано в приложении, чтобы обрыв не приводил к потере ответа:

- фронтенд повторяет GET/HEAD и идемпотентные операции попытки
  (`start`, `answers`, `check`, `submit`) при сетевом обрыве и ответах
  408/425/429/502/503/504 — с экспоненциальной задержкой, джиттером и учётом
  `Retry-After` (backend отдаёт его при 503 «База данных занята»);
- `submit` идемпотентен: повтор уже завершённой попытки возвращает тот же
  результат, поэтому повтор безопасен;
- nginx закрывает idle-соединение через 3 минуты (`keepalive_timeout 3m`,
  `so_keepalive=30s:10s:3`) — раньше типичного 5-минутного таймаута NAT,
  поэтому браузер получает корректный FIN/GOAWAY, а не «мёртвый» сокет;
  HTTP/2-сессия не рвётся на 1000 запросах (`keepalive_requests 10000`);
- открытая вкладка раз в ~2 минуты шлёт GET `/nginx-health` (с джиттером),
  **в том числе свёрнутая/скрытая**: ученики часто уходят в Python/Excel.
  Это прикладной трафик, который обновляет NAT/firewall mapping даже там,
  где TCP keepalive игнорируется. При возврате на вкладку/окно сигнал
  отправляется внеочередно. Health-check намеренно без `AbortController`,
  чтобы Firefox не показывал `NS_BINDING_ABORTED` на нашем же таймауте;
- `NS_BINDING_ABORTED` от Firefox считается сетевым сбоем и повторяется
  (это отмена браузером, а не пользователем).

Если ошибка появляется **на загрузке страницы** (страница ошибки Firefox, а
не тост в приложении) — это обрыв между браузером и nginx, и его нужно искать
в сети/провайдере/балансировщике: приложение в этот момент может быть
полностью здорово.

