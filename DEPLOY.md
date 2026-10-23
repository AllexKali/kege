# Деплой в интернет и CI/CD

Документ для тех, кто раньше не занимался CI/CD. Читается сверху вниз.

---

## 1. Что такое CI и CD простыми словами

- **CI (Continuous Integration)** — «проверка на каждый коммит». Как только вы делаете
  `git push`, GitHub автоматически запускает тесты (наш pytest) и сборку фронтенда.
  Если что-то сломалось — вы узнаете об этом сразу, а не на сервере.
- **CD (Continuous Delivery/Deployment)** — «автоматическая выкладка». Когда вы ставите
  тег версии (`v1.0.0`), сервер сам собирает свежие Docker-образы и перезапускает
  приложение. Руками ничего копировать не нужно.

В проекте уже настроено:

| Файл | Что делает |
|------|------------|
| `.github/workflows/ci.yml` | на каждый push/PR: тесты backend (pytest + PostgreSQL) и проверки frontend (lint, типы, сборка) |
| `.github/workflows/deploy.yml` | по тегу `v*` или вручную: сборка и перезапуск на интернет-сервере |
| `docker-compose.prod.yml` | продакшн-стек: PostgreSQL + backend + frontend + nginx (HTTPS) + мониторинг (Loki/Grafana/Alloy) + бэкапы БД и медиа |
| `.env.prod.example` | образец файла с секретами и адресами |
| `frontend/Dockerfile` | сборка фронтенда в отдельный образ |

> **Важно про интернет.** Сервер в интернете обычно **недоступен из интернета**.
> Поэтому GitHub не может «дотянуться» до него. Решение — **self-hosted runner**:
> небольшая программа от GitHub, которая ставится **на сам сервер** и ждёт команд.
> Она имеет доступ и к вашему коду, и к Docker на сервере. Никакие «дырки» наружу не нужны.

---

## 2. Требования к серверу

- Linux (Ubuntu/Debian подойдёт лучше всего).
- Установлены **Docker** и **Docker Compose v2** (команда `docker compose ...`).
- Установлен **git**.
- Доступ в интернет для `git pull` и загрузки пакетов/образов (либо внутренние зеркала).
- Открыты порты **80** и **443** (nginx: HTTPS и редирект на него) и порт
  **3001** (Grafana). Backend и frontend наружу не публикуются — они доступны
  только через nginx и с самого сервера (localhost).

Установка Docker (одной командой на Ubuntu):
```bash
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER   # чтобы работать с Docker без sudo (перелогиниться)
```

---

## 3. Первый запуск вручную (чтобы убедиться, что всё работает)

На сервере:
```bash
# 1. Клонируем репозиторий в удобный каталог
sudo mkdir -p /opt/kege && sudo chown $USER /opt/kege
git clone git@github.com:AllexKali/kege.git /opt/kege
cd /opt/kege

# 2. Готовим настройки
cp .env.prod.example .env
nano .env     # заполнить POSTGRES_PASSWORD, SECRET_KEY, адреса (см. раздел 4)

# 3. Собираем и запускаем
docker compose -f docker-compose.prod.yml up -d --build

# 4. Проверяем
docker compose -f docker-compose.prod.yml ps
curl -s http://localhost:8000/health
```

Открыть в браузере:
- платформа — `https://<адрес-сервера>` (фронтенд и API на одном origin через
  nginx). Если задан публичный домен и `LETSENCRYPT_ENABLED=true` — сертификат
  Let's Encrypt выпустится автоматически (см. раздел 4.1). Иначе будет
  самоподписанный, и браузер покажет предупреждение.
- логи и мониторинг (Grafana) — `http://<адрес-сервера>:3001` (логин `admin`, пароль
  из `GRAFANA_ADMIN_PASSWORD`; дашборд «KEGE — логи»)

Интерактивная документация API (`/docs`) в продакшене **выключена**
(`DOCS_ENABLED=false`). Чтобы временно включить — поставьте `DOCS_ENABLED=true` в `.env`,
перезапустите web и откройте `https://<адрес-сервера>/docs`.

Миграции БД применяются автоматически при старте backend (в него «вшита» команда
`alembic upgrade head`).

---

## 4. Настройка `.env` (самое важное место)

Файл `.env` лежит рядом с `docker-compose.prod.yml`, в git не попадает (он в `.gitignore`).

```ini
POSTGRES_PASSWORD=придумайте-сложный-пароль
SECRET_KEY=сгенерируйте-командой: openssl rand -hex 32

# Публичный домен, по которому пользователи открывают платформу.
# Для Let's Encrypt здесь должен быть именно домен, а не IP.
SERVER_NAME=example.com

# Адрес, по которому открывается платформа. Через nginx фронтенд и API живут на
# одном origin (HTTPS, порт 443), поэтому адрес один. Должен совпадать с SERVER_NAME.
NUXT_PUBLIC_API_BASE=https://example.com

# Разрешённые origin'ы для CORS. Через nginx CORS не нужен (один origin).
CORS_ORIGINS=https://example.com,https://www.example.com

# --- TLS: автоматический сертификат Let's Encrypt ---
LETSENCRYPT_ENABLED=true
LETSENCRYPT_EMAIL=admin@example.com
# По умолчанию: SERVER_NAME и www.SERVER_NAME
# LETSENCRYPT_DOMAINS=example.com,www.example.com

# --- Grafana (логи и мониторинг) ---
# Пароль администратора Grafana (логин admin). Придумайте свой — без него
# продакшн-стек не запустится.
GRAFANA_ADMIN_PASSWORD=придумайте-сложный-пароль
# Порт, на котором открывается Grafana (по умолчанию 3001).
GRAFANA_PORT=3001
```

Частая ошибка: указать `localhost` в `SERVER_NAME`/`NUXT_PUBLIC_API_BASE`, когда
пользователи сидят за другими машинами — тогда браузер будет стучаться «сам в себя».
Указывайте реальный домен или IP сервера. `NUXT_PUBLIC_API_BASE` читается при
запуске контейнера, поэтому после смены адреса пересоздайте frontend:

```bash
docker compose -f docker-compose.prod.yml up -d frontend
# если в браузере остался старый адрес — с пересборкой:
docker compose -f docker-compose.prod.yml up -d --build frontend
```

> **Важно.** `NUXT_PUBLIC_API_BASE` должен указывать на **тот же домен**, по
> которому открыта платформа. Если там IP, а платформа открыта по домену — это
> два разных origin'а, и браузер заблокирует запросы к API с ошибкой CORS
> (`No 'Access-Control-Allow-Origin' header...`). Через nginx CORS не нужен:
> API должен вызываться по адресу самого сайта, тогда запросы same-origin.

---

## 4.1. Сертификат Let's Encrypt (чтобы не было предупреждения браузера)

nginx-контейнер умеет сам получать и продлевать сертификат по протоколу
HTTP-01. Сертификат выпускается на домены из `LETSENCRYPT_DOMAINS`
(по умолчанию `SERVER_NAME` + `www.SERVER_NAME`).

Что должно быть готово **до** включения:

1. **DNS.** `A`-записи домена и `www` указывают на публичный IP сервера:
   ```bash
   dig +short example.com
   dig +short www.example.com
   # публичный IP самого сервера — должен совпасть с выводом выше:
   curl -s https://ifconfig.me; echo
   ```
2. **Порт 80 открыт снаружи** и в `.env` стоит `HTTP_PORT=80` (Let's Encrypt
   проверяет домен по HTTP). Порт 443 — тоже.
3. В `.env`:
   ```ini
   SERVER_NAME=example.com
   NUXT_PUBLIC_API_BASE=https://example.com
   CORS_ORIGINS=https://example.com,https://www.example.com
   LETSENCRYPT_ENABLED=true
   LETSENCRYPT_EMAIL=admin@example.com
   ```

Запуск/обновление:

```bash
docker compose -f docker-compose.prod.yml up -d --build nginx
# фронтенд должен ходить на домен, а не на IP:
docker compose -f docker-compose.prod.yml up -d --build frontend web
```

Сертификат выпускается в фоне при старте контейнера (nginx при этом уже
работает и отдаёт ACME-челлендж), затем копируется в `./nginx/certs` и nginx
перезагружается. Следить за процессом:

```bash
docker compose -f docker-compose.prod.yml logs -f nginx | grep -i letsencrypt
```

Проверка, что сертификат настоящий и покрывает оба имени:

```bash
# без -k! Должно отработать без предупреждений
curl -sSI https://example.com/ | head -1
echo | openssl s_client -connect example.com:443 -servername example.com 2>/dev/null \
  | openssl x509 -noout -issuer -subject -dates -ext subjectAltName
# редирект www → apex
curl -sSI https://www.example.com/ | grep -i '^location'
```

Ожидаемо: `issuer=C = US, O = Let's Encrypt, CN = R11` (или другой их CA),
`subjectAltName` содержит `DNS:example.com, DNS:www.example.com`,
`Location: https://example.com/...`.

Сертификат продлевается автоматически (certbot проверяет состояние дважды в
день, продление — за 30 дней до истечения). Ручной перезапуск выдачи:

```bash
docker compose -f docker-compose.prod.yml restart nginx
```

Полезные детали:

- Состояние certbot лежит в томе `kege_letsencrypt`; копия сертификата — в
  `./nginx/certs` (этот каталог в `.gitignore`). `docker compose ... down -v`
  удалит том, и сертификат будет выпущен заново — не делайте этого без нужды
  (у Let's Encrypt есть лимиты на повторную выдачу).
- **Проверка без расхода лимитов.** Поставьте `LETSENCRYPT_STAGING=true` и
  перезапустите nginx: выдача пройдёт на тестовом CA (браузер сертификат не
  примет — это нормально). Убедившись, что ошибок нет, верните `false` и
  удалите тестовый сертификат, иначе certbot продолжит его продлевать:
  ```bash
  docker compose -f docker-compose.prod.yml exec nginx sh -c \
    'rm -rf /etc/letsencrypt/live/example.com /etc/letsencrypt/archive/example.com \
            /etc/letsencrypt/renewal/example.com.conf'
  docker compose -f docker-compose.prod.yml restart nginx
  ```
- Если выдача не проходит, в логах будет строка `[letsencrypt] не удалось
  получить сертификат — повтор через 3600s`. Причины: DNS ещё не указывает на
  сервер, порт 80 закрыт файрволом/провайдером, домен за прокси/CDN.
  Повтор — раз в час, чтобы не упереться в лимиты ACME.
- Свой сертификат (купленный или выданный иначе) тоже можно использовать:
  положите `fullchain.pem` и `privkey.pem` в `./nginx/certs` и поставьте
  `LETSENCRYPT_ENABLED=false` — скрипт существующие файлы не перезаписывает.
  Учтите: при выключенном Let's Encrypt копия его сертификата в `./nginx/certs`
  больше не продлевается — после истечения предупреждение браузера вернётся.

---

## 5. Установка self-hosted runner (для автоматического деплоя)

1. В GitHub откройте репозиторий → **Settings** → **Actions** → **Runners** →
   **New self-hosted runner** → выберите Linux.
2. GitHub покажет готовые команды. Выполните их **на сервере** (в каталоге, который
   GitHub укажет, например `/opt/actions-runner`).
   При регистрации на вопрос про **labels** укажите через запятую: `self-hosted,kege`
   (метки важны — в `deploy.yml` стоит `runs-on: [self-hosted, kege]`).
3. Установите runner как службу, чтобы он переживал перезагрузку:
   ```bash
   sudo ./svc.sh install
   sudo ./svc.sh start
   ```
4. Проверьте: в GitHub (Settings → Actions → Runners) статус будет **Idle** —
   runner на связи.

> Пользователь, под которым работает runner, должен иметь доступ к `docker`
> (состоять в группе `docker`). Если нет — выдайте: `sudo usermod -aG docker <user>`.

### Куда runner скачивает проект

Runner клонирует репозиторий в свою рабочую папку (например
`/opt/actions-runner/_work/kege/kege`). Именно там должен лежать `.env`:

```bash
# узнать точный путь можно из лога job, либо положить .env после первого прогона
# и нажать Re-run — файл сохраняется, т.к. в deploy.yml стоит clean: false.
```

---

## 6. Как теперь выкладывать обновления

```bash
# 1. Обычная работа: коммит и push — GitHub сам прогонит тесты (CI)
git add .
git commit -m "Новая фича"
git push

# 2. Когда надо выложить на сервер — ставим тег версии
git tag v1.0.0
git push origin v1.0.0
```

После push тега откроется вкладка **Actions → Deploy (intranet)**. Job:
1. возьмёт свежий код,
2. соберёт образы,
3. перезапустит контейнеры,
4. дождётся, что backend отвечает на `/health`.

Кнопкой **Run workflow** на вкладке Actions можно выложить и без тега.

---

## 7. Ручной деплой (если runner пока не нужен)

На сервере в каталоге с проектом:
```bash
git pull
docker compose -f docker-compose.prod.yml up -d --build
```

---

## 8. Частые проблемы

| Симптом | Причина / решение |
|---------|-------------------|
| Браузер пишет «Подключение не защищено» / ошибка сертификата | Работает самоподписанный сертификат. Включите Let's Encrypt (раздел 4.1: `LETSENCRYPT_ENABLED=true`, публичный домен, открытый порт 80) либо положите настоящие `fullchain.pem` и `privkey.pem` в `./nginx/certs` и перезапустите nginx: `docker compose -f docker-compose.prod.yml restart nginx` |
| Сертификат Let's Encrypt не выпускается | Смотрите `docker compose -f docker-compose.prod.yml logs nginx \| grep -i letsencrypt`. Проверьте: домен из `LETSENCRYPT_DOMAINS` резолвится в этот сервер, снаружи открыт порт 80, `HTTP_PORT=80`, домен не за CDN/прокси. Повтор — автоматически раз в час |
| `No 'Access-Control-Allow-Origin' header is present` (CORS) | `NUXT_PUBLIC_API_BASE` указывает не на тот адрес, по которому открыт сайт (например, на IP вместо домена) — браузер видит два origin'а. Поставьте `NUXT_PUBLIC_API_BASE=https://<домен>` = `https://SERVER_NAME`, добавьте домен в `CORS_ORIGINS` и пересоздайте frontend: `docker compose -f docker-compose.prod.yml up -d --build frontend web`. Проверка: `curl -k https://<домен>/ \| grep -o 'apiBase:"[^"]*"'` должен показать домен |
| Открыли `https://www.<домен>`, а часть запросов падает | `www` редиректит на apex (в nginx). Если редиректа нет — пересоберите nginx: `docker compose -f docker-compose.prod.yml up -d --build nginx`. Сертификат должен покрывать `www` (по умолчанию `LETSENCRYPT_DOMAINS` включает его) |
| nginx не стартует: `bind() ... address already in use` | Порты 80/443 заняты другим сервисом. Освободите их или поменяйте `HTTP_PORT`/`HTTPS_PORT` в `.env` |
| Не открывается старый `http://<сервер>:3000` | Backend и frontend больше не публикуются наружу. Открывайте платформу по `https://<SERVER_NAME>` |
| Платформа открывается, но запросы к API падают | `NUXT_PUBLIC_API_BASE` должен совпадать с адресом, по которому открыта платформа; после смены адреса пересоздайте frontend |
| Фронтенд открывается, но запросы падают с ошибкой CORS | Через nginx CORS не нужен: фронтенд должен обращаться к API по своему же адресу (`NUXT_PUBLIC_API_BASE` = `https://<SERVER_NAME>`). Если запросы идут на IP/другой домен — исправьте адрес (см. строку про CORS выше) |
| Backend не стартует | Смотрите логи: `docker compose -f docker-compose.prod.yml logs web`. Часто не задан `SECRET_KEY` или `POSTGRES_PASSWORD` |
| Сборка frontend падает в изолированной сети | Nuxt при сборке скачивает шрифты и пакеты. Нужен доступ в интернет или внутренние зеркала (npm и fonts) |
| Порт занят | Поменяйте `HTTP_PORT`/`HTTPS_PORT` (или `BACKEND_PORT`/`FRONTEND_PORT`) в `.env` |
| Runner не видит `.env` | Файл должен лежать в рабочей папке runner'а; в `deploy.yml` включён `clean: false`, чтобы он не удалялся |

---

## 9. Откат на предыдущую версию

```bash
git checkout <прошлый-тег-или-коммит>
docker compose -f docker-compose.prod.yml up -d --build
```

Данные в базе (том `kege_pgdata`) при этом сохраняются — файлы задач сервер не
хранит (они каждый раз скачиваются с kompege.ru по запросу).
Полный сброс (удалит данные!) — `docker compose -f docker-compose.prod.yml down -v`.

---

## 10. Резервные копии БД и медиа

В продакшн-стеке есть сервис `db_backup`: он раз в сутки снимает `pg_dump` и
кладёт дамп в каталог `./backups` на хосте, рядом с `docker-compose.prod.yml`.
Там же он архивирует собственное хранилище медиа (том `kege_media`) в
`kege_media_<метка>.tar.gz` — файлы заданий (ТЗ, раздел 7.3). Дампы лежат не в
томе Docker, а на диске, поэтому переживают `down` и даже `down -v`.

Настройки в `.env` (необязательные — есть значения по умолчанию):

```ini
BACKUP_INTERVAL_SECONDS=86400   # период между дампами (24 часа)
BACKUP_RETENTION_DAYS=14        # сколько дней хранить дампы
BACKUP_MEDIA=true               # архивировать ли том медиа kege_media
```

Перед первым запуском создайте каталог сами (иначе Docker создаст его от root):

```bash
mkdir -p backups
```

Проверить, что бэкапы идут:

```bash
docker compose -f docker-compose.prod.yml logs db_backup
ls -lh backups/
```

Восстановление из дампа (сначала остановите backend, чтобы в БД никто не писал):

```bash
docker compose -f docker-compose.prod.yml stop web
docker compose -f docker-compose.prod.yml exec -T db \
  pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists \
  < backups/kege_20260101T030000Z.dump
docker compose -f docker-compose.prod.yml start web
```

Восстановление медиа — распакуйте архив в том `kege_media`. Проще всего так:
скопируйте содержимое архива в работающий контейнер backend (он держит том):

```bash
docker compose -f docker-compose.prod.yml cp backups/kege_media_20260101T030000Z.tar.gz web:/tmp/media.tar.gz
docker compose -f docker-compose.prod.yml exec -T web \
  sh -c "tar -xzf /tmp/media.tar.gz -C /app/media && rm /tmp/media.tar.gz"
```

> **Важно.** Дампы на том же диске не спасут при отказе диска. Периодически
> копируйте каталог `./backups` на сетевую папку или во внешнее хранилище.

---

## 11. Что дальше можно улучшить

- Вынести секреты в **GitHub Secrets** и передавать их в job, вместо файла `.env`.
