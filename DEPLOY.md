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
| `docker-compose.prod.yml` | продакшн-стек: PostgreSQL + backend + frontend + nginx (HTTPS) + мониторинг (Loki/Grafana/Alloy/Prometheus/cAdvisor) + бэкапы БД и медиа |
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
- Открыты порты **80** и **443** (nginx: HTTPS и редирект на него). Backend и frontend наружу не публикуются — они доступны только через nginx и с самого сервера (localhost). Порт **3001** (Grafana) наружу открывать не обязательно и не рекомендуется: используйте SSH-туннель или nginx с basic-auth на отдельном домене (см. [`DEVOPS.md`](DEVOPS.md), раздел 4.3).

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
  nginx; сертификат по умолчанию самоподписанный — браузер покажет предупреждение)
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

# Имя (или IP) сервера, по которому пользователи открывают платформу.
# Попадёт в самоподписанный TLS-сертификат nginx.
SERVER_NAME=kege.local

# Адрес, по которому открывается платформа. Через nginx фронтенд и API живут на
# одном origin (HTTPS, порт 443), поэтому адрес один. Должен совпадать с SERVER_NAME.
NUXT_PUBLIC_API_BASE=https://kege.local

# Разрешённые origin'ы для CORS. Через nginx CORS не нужен (один origin).
CORS_ORIGINS=https://kege.local

# --- Grafana (логи и мониторинг) ---
# Пароль администратора Grafana (логин admin). Придумайте свой — без него
# продакшн-стек не запустится.
GRAFANA_ADMIN_PASSWORD=придумайте-сложный-пароль
# Порт, на котором открывается Grafana (по умолчанию 3001).
GRAFANA_PORT=3001
```

Частая ошибка: указать `localhost` в `SERVER_NAME`/`NUXT_PUBLIC_API_BASE`, когда
пользователи сидят за другими машинами — тогда браузер будет стучаться «сам в себя».
Указывайте реальный IP или доменное имя сервера. Адрес фронтенда **вшивается при
сборке**, поэтому после смены `NUXT_PUBLIC_API_BASE` нужно пересобрать frontend:
`docker compose -f docker-compose.prod.yml up -d --build frontend`.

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

CI проверяет конфигурацию Grafana-дашбордов и Alloy. После деплоя CD принудительно пересоздаёт только Alloy и валидирует конфиг внутри запущенного контейнера. Grafana подхватывает provisioned-дашборды по своему 30-секундному интервалу обновления.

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
| Браузер пишет «Подключение не защищено» / ошибка сертификата | Используется самоподписанный сертификат nginx. Примите исключение в браузере либо положите настоящие `fullchain.pem` и `privkey.pem` в `./nginx/certs` и перезапустите nginx: `docker compose -f docker-compose.prod.yml restart nginx` |
| nginx не стартует: `bind() ... address already in use` | Порты 80/443 заняты другим сервисом. Освободите их или поменяйте `HTTP_PORT`/`HTTPS_PORT` в `.env` |
| Не открывается старый `http://<сервер>:3000` | Backend и frontend больше не публикуются наружу. Открывайте платформу по `https://<SERVER_NAME>` |
| Платформа открывается, но запросы к API падают | `NUXT_PUBLIC_API_BASE` должен совпадать с `SERVER_NAME`; после смены адреса пересоберите frontend |
| Фронтенд открывается, но запросы падают с ошибкой CORS | Возможно только при прямом доступе к backend. Через nginx CORS не нужен — проверьте `CORS_ORIGINS` в `.env` и перезапустите: `docker compose -f docker-compose.prod.yml up -d` |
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

Данные в базе (том `kege_pgdata`) при этом сохраняются — медиа лежит в томе
`kege_media` или в S3-бакете (в зависимости от `MEDIA_STORAGE_BACKEND`), внешние
файлы kompege.ru скачиваются по запросу.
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

### 10.1. Медиа в S3-хранилище (Beget)

Если в `.env` задано `MEDIA_STORAGE_BACKEND=s3`:

- новые файлы загружаются в бакет и **не занимают** локальный том `kege_media`;
- архивировать том медиа бессмысленно — задайте `BACKUP_MEDIA=false`;
- резервное копирование бакета настройте средствами провайдера или `rclone`;
- файлы, загруженные до переключения, остаются на томе и продолжают читаться;
- бакет создаётся только в панели Beget (API создания бакетов недоступен).

Полная инструкция и список переменных — [`docs/media-storage.md`](docs/media-storage.md).

---

## 11. Что дальше можно улучшить

> Скорость, доступность и `ERR_CONNECTION_RESET` в РФ разобраны отдельно:
> [`DEVOPS.md`](DEVOPS.md).

- Вынести секреты в **GitHub Secrets** и передавать их в job, вместо файла `.env`.
