# nginx для продакшн-стека KEGE: HTTPS-реверс-прокси перед frontend и backend.
#
# Базовый alpine-образ nginx не содержит CLI openssl, а он нужен для
# автоматической генерации самоподписанного сертификата при первом запуске.
FROM nginx:1.27-alpine

# Зеркало пакетов Alpine. По умолчанию используется официальный CDN (как в CI).
# Если из вашей сети dl-cdn.alpinelinux.org недоступен, переопределите при сборке:
#   APK_MIRROR=mirror.yandex.ru docker compose -f docker-compose.prod.yml build nginx
# (в docker-compose.prod.yml значение прокидывается из .env).
ARG APK_MIRROR=
RUN if [ -n "$APK_MIRROR" ]; then \
        sed -i "s|dl-cdn.alpinelinux.org|${APK_MIRROR}|g" /etc/apk/repositories; \
    fi \
    && apk add --no-cache openssl

# Скрипты из /docker-entrypoint.d выполняются автоматически при старте контейнера.
# Наш скрипт генерирует самоподписанный сертификат, если настоящий ещё не подложен.
# chmod +x обязателен: nginx запускает только исполняемые .sh (иначе игнорирует).
# sed убирает CRLF: при сборке на Windows рабочая копия может содержать
# \r\n, из-за чего `set -e` внутри контейнера падает с "illegal option -".
COPY docker-entrypoint.d/10-self-signed-cert.sh /docker-entrypoint.d/10-self-signed-cert.sh
RUN sed -i 's/\r$//' /docker-entrypoint.d/10-self-signed-cert.sh \
    && chmod +x /docker-entrypoint.d/10-self-signed-cert.sh
