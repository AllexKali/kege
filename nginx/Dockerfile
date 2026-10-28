# nginx для продакшн-стека KEGE: HTTPS-реверс-прокси перед frontend и backend.
#
# Базовый образ намеренно не alpine: CLI openssl нужен для автоматической
# генерации самоподписанного сертификата при первом запуске, а в alpine-варианте
# его приходится доставлять через `apk add` — это лишняя зависимость от сети и
# зеркал Alpine при каждой сборке (в РФ dl-cdn.alpinelinux.org доступен не всегда,
# а mirror.yandex.ru отдаёт alpine по пути /mirrors/alpine, не /alpine).
# В Debian-образе nginx openssl уже есть (/usr/bin/openssl).
FROM nginx:1.27

# Скрипты из /docker-entrypoint.d выполняются автоматически при старте контейнера.
# Наш скрипт генерирует самоподписанный сертификат, если настоящий ещё не подложен.
# chmod +x обязателен: nginx запускает только исполняемые .sh (иначе игнорирует).
# sed убирает CRLF: при сборке на Windows рабочая копия может содержать
# \r\n, из-за чего `set -e` внутри контейнера падает с "illegal option -".
COPY docker-entrypoint.d/10-self-signed-cert.sh /docker-entrypoint.d/10-self-signed-cert.sh
RUN sed -i 's/\r$//' /docker-entrypoint.d/10-self-signed-cert.sh \
    && chmod +x /docker-entrypoint.d/10-self-signed-cert.sh \
    && mkdir -p /var/cache/nginx/kege \
    && chown nginx:nginx /var/cache/nginx/kege
