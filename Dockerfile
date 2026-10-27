# ---- Base stage ----
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN sed -i 's/deb.debian.org/mirror.yandex.ru/g' /etc/apt/sources.list.d/debian.sources || sed -i 's/deb.debian.org/mirror.yandex.ru/g' /etc/apt/sources.list

# System deps (for psycopg2, cryptography, etc.)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# ---- Dependencies stage ----
FROM base AS deps

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# ---- Runtime stage ----
FROM base AS runtime

COPY --from=deps /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=deps /usr/local/bin /usr/local/bin

COPY . .

EXPOSE 8000

# Run migrations and start server.
# --log-config включает структурные JSON-логи (их собирает Grafana Alloy → Loki).
#
# --workers: один процесс uvicorn обрабатывает запросы строго по очереди на
#   синхронных участках; при 30 учениках и импорте КИМ сайт «замирает». Несколько
#   воркеров дают параллелизм. Число задаётся WEB_CONCURRENCY (по умолчанию 2).
# --proxy-headers + --forwarded-allow-ips: backend стоит за nginx в Docker-сети.
#   Без этого request.client.host у всех равен IP nginx, и лимит неудачных
#   входов по IP блокирует сразу всю школу. X-Forwarded-For перезаписывается
#   в nginx, поэтому доверять прокси можно.
# --timeout-keep-alive 65: nginx держит keep-alive 65 секунд, backend — чуть
#   дольше, чтобы не рвать соединения.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${WEB_CONCURRENCY:-2} --proxy-headers --forwarded-allow-ips='*' --timeout-keep-alive 65 --log-config app/core/logging_config.json"]