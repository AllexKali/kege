# DEVOPS: скорость и доступность в России (декабрь 2026)

Документ отвечает на два практических вопроса:

1. Почему сайт долго грузится и периодически «пропадает» из браузера.
2. Что сделать, чтобы он стабильно работал у пользователей в РФ.

Сначала — что уже исправлено в репозитории, затем диагностика
`ERR_CONNECTION_RESET`, затем требования к хостингу и настройка сервера.

---

## 1. Что уже исправлено в коде

| Проблема | Было | Стало |
|---|---|---|
| После деплоя сайт отдаёт 502 | nginx резолвил `web`/`frontend` один раз при старте; после пересоздания контейнеров IP менялся, nginx ходил на старый | `resolver 127.0.0.11` + переменные в `proxy_pass`: адрес проверяется на каждом запросе (`nginx/conf.d/default.conf`) |
| Долгая первая загрузка | 15 МБ статики уходили без сжатия | `nitro.compressPublicAssets` (заранее собранные `.gz`/`.br`) + `gzip` в nginx |
| Повторные заходы качали всё заново | без кэша | `/_nuxt/*` и `/_fonts/*` — `immutable` на 1 год, HTML и `/_nuxt/builds/latest.json` — `no-cache` |
| Сайт «замирал» при нагрузке | 1 процесс uvicorn | `--workers ${WEB_CONCURRENCY}` (по умолчанию 2) |
| Блокировка входа для всей школы | backend не доверял `X-Forwarded-For`, все пользователи выглядели как IP nginx | `--proxy-headers --forwarded-allow-ips=*`, nginx перезаписывает `X-Forwarded-For` |
| Каждое открытие задания ждало kompege.ru | файл скачивался заново | дисковый кэш в томе `kege_media` (7 дней), общий HTTP-клиент, параллельная загрузка архивов |
| Диск забивался логами Docker | без ограничений | ротация `10m × 3` у всех сервисов + проверка свободного места в деплое |
| Первые запросы после старта — 502 | nginx стартовал раньше backend | healthcheck'и и `depends_on: service_healthy` |
| «Сохранить ответ»/«Завершить попытку» висят, затем сайт «ложится» | фоновое закрытие просроченных попыток держало `FOR UPDATE` на сотнях строк; не было индексов по попыткам и ответам | пачки по 50 + advisory-lock, индексы, `lock_timeout=5s`, разделение таймаутов nginx |
| Вход класса на несколько секунд «подвешивал» весь API | bcrypt (~0,25 с на пароль) выполнялся прямо в event loop воркера; 30 одновременных входов блокировали все запросы | проверка/хеширование пароля вынесены в отдельный пул потоков (`app/core/security.py`), event loop остаётся отзывчивым |
| Короткий сетевой сбой выбрасывал ученика на логин | любая ошибка `/auth/me` очищала токен, вход не повторялся | выход только при реальном 401/403; при сети/5xx токен сохраняется, вход повторяется по общей политике клиента |
| Каждое сохранение ответа тянуло все условия варианта | `select(Task)` загружал `text`/`solve_text` всех заданий варианта | `load_only(...)` — только поля, нужные для проверки ответа (`app/api/attempts.py`) |
| Деплой падал на старте nginx: `keepalive_timeout directive is duplicate` | базовый `nginx.conf` уже задаёт `keepalive_timeout` на уровне `http`, а `conf.d/default.conf` повторял директиву в том же контексте | `keepalive_timeout 3m` перенесён в HTTPS `server`-блок; CI проверяет `nginx -t` |
| После 3–5 минут простоя браузер получает `ERR_CONNECTION_RESET` | NAT/фильтр рвёт idle-соединение; TCP keepalive от nginx не всегда обновляет его таймер | открытая вкладка раз в ~2 минуты шлёт GET `/nginx-health` (`connectionKeepalive.client.ts`), с джиттером и **в том числе свёрнутая**; nginx закрывает idle-сессию через 3 минуты, чтобы не оставлять «мёртвый» сокет |
| После возврата на вкладку Firefox показывает `NS_BINDING_ABORTED` | браузер отменяет запрос сам, а клиент считал это осознанным `AbortError` и не повторял; health-check дополнительно отменялся по 10-секундному таймауту | `NS_BINDING_ABORTED` считается сетевым сбоем и повторяется; у health-check убран `AbortController` |
| Часть иконок в сайдбаре не отображалась | локальный бандл `@nuxt/icon` сканировал только `.vue`/`.tsx`, а имена иконок меню заданы в `.ts` | в `clientBundle.scan.globInclude` добавлены `.ts`/`.js`: иконки «шкала», «пользователи», «предметы», «обзор» и сортировка таблиц теперь попадают в сборку |

Что нужно сделать руками после обновления:

```bash
# на сервере, в каталоге проекта
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml ps        # все сервисы healthy
```

Если в `.env` не задан `WEB_CONCURRENCY`, будет 2 воркера — этого достаточно
для 2 vCPU. На 4 vCPU поставьте 4.

Замер на момент составления документа: 379 файлов JS/CSS/HTML/SVG весят 13,4 МБ, после
gzip — 2,8 МБ (**−79%**). Nitro кладёт рядом `.gz` и `.br` (по 294 файла),
поэтому каталог `.output/public` на диске занимает ~21,6 МБ — это нормально.
Каталог `remote-cache` (скачанные с kompege.ru файлы) исключён из бэкапа медиа:
это восстановимый кэш, а не пользовательские данные.

### 1.1. Зависание на «Сохранить ответ» и «Завершить попытку»

**Важно:** на `/api/v1/attempts/*` нет rate-limit'а. Ограничение попыток входа
(`LOGIN_*`) действует только на `/api/v1/auth/login`, поэтому «бан» сохранения
ответа — не причина. Симптом «вечная загрузка, потом сайт лёг» даёт связка:

1. У назначения наступил дедлайн, и фоновая задача начала закрывать **все**
   просроченные попытки одной транзакцией с `SELECT ... FOR UPDATE`.
2. Пока она их проверяет, `UPDATE` от «Завершить попытку» и сохранение ответов
   ждут освобождения строк. В PostgreSQL `lock_timeout` по умолчанию равен 0 —
   то есть ждут бесконечно.
3. Запросы копят соединения из пула, воркеры заняты, сайт перестаёт отвечать.
   nginx в это время держит запрос до 300 секунд — для ученика это «вечная
   загрузка».

Что исправлено в коде:

- фоновое закрытие идёт пачками по 50 попыток, а не «все сразу»;
- монитор запускается в каждом воркере, но работает только тот, кто взял
  advisory-lock PostgreSQL (остальные пропускают тик);
- добавлены индексы `test_attempts`, `student_answers`, `assignments.deadline`;
- на соединениях PostgreSQL выставлены `lock_timeout=5s`,
  `statement_timeout=120s`, `idle_in_transaction_session_timeout=60s`;
- сохранение и сдача берут строку попытки через `SELECT ... FOR UPDATE`, поэтому
  финализатор пропускает её (`SKIP LOCKED`) и не перезаписывает итог; повторная
  сдача идемпотентна и возвращает уже выставленный результат;
- если блокировку всё же не удалось взять за 5 секунд, API отвечает
  `503` + `Retry-After`, а не висит до таймаута nginx;
- nginx отдаёт обычный `/api/` максимум за 60 секунд; 300 секунд оставлены
  только импорту КИМ и скачиванию архивов;
- страница разбора уже сданной попытки больше не запускает закрытие чужих
  попыток.

Настройки можно менять в `.env` (см. `.env.prod.example`):
`DB_LOCK_TIMEOUT_MS`, `EXPIRED_ATTEMPTS_CHECK_SECONDS`,
`EXPIRED_ATTEMPTS_BATCH_SIZE`, `EXPIRED_ATTEMPTS_MAX_PER_RUN`.

Диагностика на сервере, если симптом повторится:

```bash
# Кто кого ждёт и нет ли «забытых» транзакций
docker compose -f docker-compose.prod.yml exec -T db psql -U postgres -d kege -c "
SELECT pid, state, wait_event_type, wait_event, xact_start,
       now() - xact_start AS xact_age, left(query, 120) AS query
FROM pg_stat_activity
WHERE datname = 'kege'
ORDER BY xact_start NULLS LAST;"

# Блокировки строк
docker compose -f docker-compose.prod.yml exec -T db psql -U postgres -d kege -c "
SELECT blocked.pid AS blocked_pid, blocking.pid AS blocking_pid,
       left(blocked.query, 100) AS blocked_query,
       left(blocking.query, 100) AS blocking_query
FROM pg_stat_activity blocked
JOIN LATERAL unnest(pg_blocking_pids(blocked.pid)) AS b(pid) ON true
JOIN pg_stat_activity blocking ON blocking.pid = b.pid
WHERE blocked.datname = 'kege';"

# Медленные запросы уже пишутся в лог PostgreSQL (log_min_duration_statement=1000)
docker compose -f docker-compose.prod.yml logs --since=30m db | grep -i "duration\|lock"

# Ошибки/таймауты nginx
docker compose -f docker-compose.prod.yml logs --since=30m nginx | grep -E " 499 | 502 | 504 "
```

Индексы создаются автоматически при `alembic upgrade head` во время деплоя.
На большой таблице `CREATE INDEX` может на несколько секунд заблокировать
запись, поэтому обновляйте сайт не в момент, когда весь класс сдаёт работу.
Проверить, что индексы на месте:

```bash
docker compose -f docker-compose.prod.yml exec -T db psql -U postgres -d kege -c "
SELECT tablename, indexname FROM pg_indexes
WHERE tablename IN ('test_attempts', 'student_answers', 'assignments')
ORDER BY tablename, indexname;"
```

---

## 2. `ERR_CONNECTION_RESET`: что это и как найти причину

`ERR_CONNECTION_RESET` — это не ошибка приложения. Это TCP RST: соединение
разорвано на сетевом уровне, до/во время TLS или HTTP. Сервер и логи Django/
FastAPI тут обычно ни при чём — запрос до них не доходит.

В РФ в 2026 году типовые причины, по убыванию вероятности:

1. **Сервер за пределами РФ.** TSPU/оператор режет или throttling'ит
   соединения к зарубежным IP, особенно TLS/HTTP2/QUIC. Лечится переносом в
   российский ДЦ.
2. **Cloudflare или другой зарубежный CDN перед сайтом.** Часть диапазонов
   Cloudflare недоступна/нестабильна из РФ. Лечится режимом DNS-only или
   российским CDN.
3. **Сломанный IPv6.** У домена есть `AAAA`, но маршрут до него не работает —
   браузер сначала пробует IPv6 и получает RST. Лечится удалением `AAAA`.
4. **MTU/MSS.** PPPoE (1492) и мобильные сети: большие TLS-записи/пакеты
   отбрасываются. Лечится `tcp_mtu_probing=1` и `ssl_buffer_size 4k`.
5. **HTTP/2 через «умный» middlebox.** Некоторые сети ломают h2. Проверяется
   `curl --http1.1`.
6. **Защита хостера (DDoS/WAF).** Режет «подозрительные» запросы, большие
   POST или частые обращения. Уточните у провайдера.
7. **Сайт на домашнем/офисном интернете.** Операторы массово блокируют
   входящие 80/443 на частных тарифах; IP может быть в чёрном списке РКН.

### 2.1. Быстрая диагностика с клиента в РФ

```bash
# 1. IPv4 и IPv6 отдельно
curl -4 -vI https://<домен>/ 2>&1 | head -40
curl -6 -vI https://<домен>/ 2>&1 | head -40

# 2. HTTP/1.1 против HTTP/2
curl --http1.1 -vI https://<домен>/ 2>&1 | head -40
curl --http2   -vI https://<домен>/ 2>&1 | head -40

# 3. TLS 1.2 против 1.3
curl --tlsv1.2 --tls-max 1.2 -vI https://<домен>/
curl --tlsv1.3 -vI https://<домен>/

# 4. Соединение рвётся на объёме? (признак MTU/DPI)
curl -v --limit-rate 100k -o NUL https://<домен>/_nuxt/<большой-файл>.js

# 5. Где именно теряется пакет
mtr -rwzbc 100 <домен>

# 6. TLS-рукопожатие без браузера
openssl s_client -connect <домен>:443 -servername <домен> -brief </dev/null
```

Дополнительно: `https://check-host.net` — проверить из 3–5 российских городов;
Chrome DevTools → Network → колонка Protocol (`h2`, `http/1.1`, `h3`).

На сервере в момент проблемы:

```bash
# RST-пакеты и переполнения
sudo tcpdump -ni any 'tcp[tcpflags] & (tcp-rst) != 0' -c 50
ss -s
dmesg -T | tail -50
sudo conntrack -S

# Что реально отдаёт nginx и какие таймауты
docker compose -f docker-compose.prod.yml exec nginx nginx -T | grep -E 'resolver|ssl_|http2|gzip'
```

В nginx 1.27 директива `http2_idle_timeout` устарела (с 1.19.7) и игнорируется:
idle-таймаут HTTP/2 тоже задаётся через `keepalive_timeout`. Поэтому старое малое
значение (65/180 с) рвало и HTTP/2-сессии, хотя в конфиге рядом стояло
`http2_idle_timeout 10m`.

### 2.2. Таблица «симптом → причина → действие»

| Симптом | Вероятная причина | Что делать |
|---|---|---|
| Рвётся после ~3–5 минут простоя, запроса нет в access-логе | NAT/фильтр или nginx закрыл idle-соединение; браузер переиспользовал мёртвый сокет | heartbeat `/nginx-health` раз в ~2 минуты (в т.ч. из свёрнутой вкладки) + `keepalive_timeout 3m` + `so_keepalive=30s:10s:3` |
| Рвётся сразу, ещё до ответа; через VPN работает | Блокировка IP/SNI, зарубежный хостинг | Перенести в РФ, сменить IP у провайдера |
| Работает по IPv4, рвётся по IPv6 | Нерабочий IPv6 | Удалить `AAAA`-запись |
| `curl --http1.1` работает, `--http2` — нет | Middlebox ломает h2 | Временно `http2 off;` в nginx, сообщить хостеру |
| Рвётся после ~1–2 КБ / на больших файлах | MTU/MSS | `net.ipv4.tcp_mtu_probing=1`, `ssl_buffer_size 4k` (уже включено) |
| Рвётся при импорте КИМ / загрузке файла | Лимит тела запроса у хостера/WAF | `client_max_body_size` (25m уже есть), отключить WAF для домена |
| Сайт «пропал» после деплоя | nginx смотрел на старый IP контейнера | Уже исправлено resolver'ом; на всякий случай `nginx -s reload` |
| Сайт «пропал» без деплоя, диск 100% | Логи/образы/бэкапы заняли диск | Ротация логов (уже есть), `docker system prune`, вынести бэкапы |
| Вход не работает у всех сразу | IP-лимит логина: все за одним NAT | `LOGIN_IP_MAX_ATTEMPTS=200` в `.env` |
| Медленно только у некоторых провайдеров | Плохой пиринг ДЦ | Сменить ДЦ/провайдера, включить BBR |

---

## 3. Хостинг в РФ: что выбрать в 2026

### 3.1. Где размещать

Подойдут российские облака/VPS в Москве или Санкт-Петербурге:

- Timeweb Cloud, Selectel, Reg.ru (PSK), Yandex Cloud, VK Cloud;
- Beget, RUVDS, FirstVDS, Aeza (российские площадки), ihor.

Не размещайте прод на Hetzner/OVH/DigitalOcean/AWS/GCP: маршруты и фильтрация
из РФ нестабильны, а «переезд» потом дороже, чем сразу выбрать РФ.

### 3.2. Ресурсы

Полный стек (PostgreSQL + FastAPI (2 воркера) + Nuxt/Nitro + nginx + Loki +
Grafana + Alloy) на 2 ГБ RAM живёт плохо: при сборке фронтенда OOM, при
нагрузке — swap. Ориентиры:

- **Минимум:** 2 vCPU / 4 ГБ / NVMe 60 ГБ. Мониторинг лучше вынести.
- **Комфортно:** 4 vCPU / 8 ГБ / NVMe 80–100 ГБ.
- **На 30–100 одновременных учеников** этого достаточно, если статика
  кэшируется (уже настроено) и импорт КИМ не запускают пачками.

Диск: NVMe, не сетевой HDD. Свободного места — не меньше 15% постоянно.

### 3.3. Домен, DNS, TLS

- Домен `.ru` у Reg.ru/Timeweb; DNS — Yandex DNS (или DNS хостера), TTL 300.
- TLS — Let's Encrypt (HTTP-01). Порт 80 должен быть открыт снаружи.
  В `./nginx/certs` кладутся `fullchain.pem` и `privkey.pem`.
- Если целевая аудитория — школы с очень старыми хранилищами корневых
  сертификатов, как запасной вариант используйте сертификат Минцифры.
- **Не включайте HTTP/3 (QUIC) сразу.** В РФ он чаще ломается, чем помогает.
  Сначала стабильный HTTP/2, потом — по результатам тестов.
- Если IPv6 у хостера нестабилен — оставьте только `A`-запись.

### 3.4. Кэширование фронтенда и CDN

Статика Nuxt/Vite хэшируется по содержимому: при изменении кода меняется имя
файла (`entry.<hash>.css`, `<hash>.js`), поэтому её можно кэшировать навсегда.
HTML-оболочка и `/_nuxt/builds/latest.json` намеренно отдаются с `no-cache`:
после пересборки браузер получает новый HTML, а тот ссылается на новые хэши.

Кэш настроен на двух уровнях:

- браузер: `/_nuxt/*` и `/_fonts/*` — `public, max-age=31536000, immutable`;
- nginx: дисковый `proxy_cache` для `/_nuxt/`, `/_nuxt/builds/`, `/_fonts/` и
  favicon (легаси-локации `/tinymce/`, `/katex/` ещё присутствуют в конфиге, но
  фронтенд их не использует). Ключ кэша включает `Accept-Encoding`, потому что
  Nitro отдаёт заранее сжатые `.br`/`.gz` и разные варианты нельзя смешивать.

Проверка после деплоя:

```bash
# entry-хэш берём из живого HTML, чтобы команда не устаревала после деплоя
entry="$(curl -s https://platformtutor.ru/ | grep -o '/_nuxt/[^"]*\.js' | head -n1)"
# кэш браузера (для хэшированных ассетов)
curl -sI "https://platformtutor.ru$entry" | grep -i cache-control
# серверный кэш: первый запрос MISS, повторный HIT
curl -sI "https://platformtutor.ru$entry" | grep -i x-cache-status
curl -sI "https://platformtutor.ru$entry" | grep -i x-cache-status
# HTML и latest.json не должны кэшироваться
curl -sI https://platformtutor.ru/ | grep -i cache-control
curl -sI https://platformtutor.ru/_nuxt/builds/latest.json | grep -i cache-control
```

CDN при правильном российском хостинге не обязателен. Если аудитория
разбросана по стране — используйте **Yandex Cloud CDN** или **Selectel CDN**
для `/_nuxt/*`. Cloudflare как прокси для РФ — источник
`ERR_CONNECTION_RESET`, лучше не использовать.

---

## 4. Настройка сервера

### 4.1. Сеть и TCP (влияет на скорость сильнее всего)

```bash
sudo tee /etc/sysctl.d/99-kege.conf >/dev/null <<'EOF'
# BBR хорошо держит скорость на каналах с потерями (мобильный интернет, РФ-пиринг)
net.core.default_qdisc = fq
net.ipv4.tcp_congestion_control = bbr

# Не чёрные дыры из-за MTU (PPPoE 1492, VPN, мобильные сети)
net.ipv4.tcp_mtu_probing = 1

net.core.somaxconn = 4096
net.ipv4.tcp_max_syn_backlog = 4096
net.ipv4.ip_local_port_range = 10240 65000
net.ipv4.tcp_fin_timeout = 15
net.ipv4.tcp_keepalive_time = 300
fs.file-max = 100000
vm.swappiness = 10
EOF
sudo sysctl --system

# Проверка: должно быть bbr
sysctl net.ipv4.tcp_congestion_control
```

Swap 2–4 ГБ (страховка от OOM при сборке, не замена RAM):

```bash
sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

### 4.2. Docker

Ограничения логов уже прописаны в `docker-compose.prod.yml`, но полезно
задать их глобально — тогда их получат и контейнеры, запущенные вручную:

```json
// /etc/docker/daemon.json
{
  "log-driver": "json-file",
  "log-opts": { "max-size": "10m", "max-file": "3" }
}
```

```bash
sudo systemctl restart docker
```

Раз в неделю (или в cron):

```bash
docker system df
docker image prune -f
docker builder prune -f --filter until=168h
```

Бэкапы (`./backups`) — на отдельный диск/в объектное хранилище. Дампы на том же
диске не спасают от «диск заполнен».

### 4.3. Что не выставлять наружу

- Grafana (`3001`) — только через SSH-туннель или nginx с basic-auth и
  отдельным доменом. Публичная Grafana — это и риск, и лишний трафик сканеров.
  Compose публикует порт для удобства — при выходе в интернет закройте его
  firewall'ом (см. [`DEPLOY.md`](DEPLOY.md), раздел 2).
- PostgreSQL (`5432`) — только внутри Docker-сети (в проде так и есть).
- Backend/frontend (`8000`/`3000`) — только `127.0.0.1` (в проде так и есть).

---

## 5. Мониторинг, который реально ловит «сайт недоступен»

Логи в Grafana — это post-mortem. Нужен внешний uptime-мониторинг:

1. **Uptime Kuma** на отдельной маленькой VPS (не на том же сервере) или
   Yandex Monitoring.
2. Проверки:
   - `https://<домен>/nginx-health` — жив ли nginx;
   - `https://<домен>/health` — живы ли backend и БД;
   - `https://<домен>/` — полный путь до фронтенда;
   - срок действия TLS-сертификата.
3. Интервал 60 секунд, 2–3 точки проверки (Москва, СПб, Екатеринбург).
4. Алерты в Telegram: 2 подряд неудачи → сообщение.
5. Дополнительно — алерты на диск < 15%, RAM > 90%, рост 5xx.

Без внешнего мониторинга «сайт стал недоступен» вы узнаёте от учеников.

---

## 6. Деплой без простоя и без OOM

Сейчас образы собираются **на сервере** (`up -d --build`). На VPS 2–4 ГБ
сборка Nuxt может занять 5–10 минут и съесть всю RAM — сайт в это время
тормозит или падает.

Правильная схема:

1. CI (GitHub Actions) собирает образы и пушит их в российский registry
   (Yandex Container Registry, Timeweb Registry).
2. На сервере: `docker compose pull && docker compose up -d`.
3. Healthcheck'и (уже есть) не дают nginx пускать трафик в неготовый backend.
4. `nginx -s reload` подхватывает новый контейнер (уже добавлено в deploy.yml).
5. Откат — тег предыдущего образа, без пересборки.

Пока registry не настроен, хотя бы не собирайте фронтенд на проде в часы
нагрузки и держите 2–4 ГБ swap.

---

## 7. Чек-лист «сайт снова недоступен»

1. `docker compose -f docker-compose.prod.yml ps` — все ли `healthy`.
2. `curl -kI https://localhost/nginx-health` с сервера — отвечает ли nginx.
3. `curl -I http://localhost:8000/health` — живы ли backend и БД.
4. `df -h /` — не закончилось ли место.
5. `docker compose ... logs --tail=100 nginx web` — 502/504/таймауты.
6. `dmesg -T | tail` — OOM killer?
7. С клиента: `curl -4` / `-6`, `--http1.1` / `--http2`, `mtr`.
8. Если рвётся только у части провайдеров — это сеть/фильтрация, а не код.

---

## 8. Что можно сделать дальше (по эффекту)

1. Собирать образы в CI и пушить в registry (убирает 5–10 минут деградации
   при каждом деплое).
2. Отдавать статику Nuxt напрямую из nginx (SPA-режим это позволяет) —
   убирает Node из пути загрузки ассетов и экономит ~150–250 МБ RAM.
3. Вынести Grafana/Loki на отдельный хост или включить retention, чтобы
   мониторинг не конкурировал с приложением за RAM/диск.
4. Добавить Prometheus + node_exporter и алерты на p95 latency и 5xx.
5. Включить российский CDN, если география пользователей расширится.
