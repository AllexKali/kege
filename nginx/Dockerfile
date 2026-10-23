# # nginx для продакшн-стека KEGE: HTTPS-реверс-прокси перед frontend и backend.
# #
# <<<<<<< HEAD
# # Базовый образ намеренно не alpine: CLI openssl нужен для автоматической
# # генерации самоподписанного сертификата при первом запуске, а в alpine-варианте
# # его приходится доставлять через `apk add` — это лишняя зависимость от сети и
# # зеркал Alpine при каждой сборке (в РФ dl-cdn.alpinelinux.org доступен не всегда,
# # а mirror.yandex.ru отдаёт alpine по пути /mirrors/alpine, не /alpine).
# # В Debian-образе nginx openssl уже есть (/usr/bin/openssl).
# FROM nginx:1.27

# # Скрипты из /docker-entrypoint.d выполняются автоматически при старте контейнера.
# # Наш скрипт генерирует самоподписанный сертификат, если настоящий ещё не подложен.
# # chmod +x обязателен: nginx запускает только исполняемые .sh (иначе игнорирует).
# # sed убирает CRLF: при сборке на Windows рабочая копия может содержать
# # \r\n, из-за чего `set -e` внутри контейнера падает с "illegal option -".
# COPY docker-entrypoint.d/10-self-signed-cert.sh /docker-entrypoint.d/10-self-signed-cert.sh
# RUN sed -i 's/\r$//' /docker-entrypoint.d/10-self-signed-cert.sh \
#     && chmod +x /docker-entrypoint.d/10-self-signed-cert.sh
# =======
# В базовом alpine-образе nginx нет CLI openssl (нужен для самоподписанного
# сертификата) и certbot (автоматическая выдача/продление Let's Encrypt).
FROM nginx:1.27-alpine

RUN apk add --no-cache openssl certbot

# Каталог ACME-челленджа: в него пишет certbot, его отдаёт nginx
# (location /.well-known/acme-challenge/ в conf.d/default.conf).
RUN mkdir -p /var/www/certbot

# Общие функции и установка сертификата (используются entrypoint-скриптами и
# certbot в качестве --deploy-hook).
COPY scripts/kege-cert-common.sh /usr/local/bin/kege-cert-common.sh
COPY scripts/kege-install-certs.sh /usr/local/bin/kege-install-certs.sh

# Скрипты из /docker-entrypoint.d выполняются автоматически при старте контейнера:
#   10 — готовит сертификат (Let's Encrypt или самоподписанный);
#   20 — запускает в фоне выдачу/продление сертификата Let's Encrypt.
# chmod +x обязателен: nginx запускает только исполняемые .sh.
COPY docker-entrypoint.d/10-self-signed-cert.sh /docker-entrypoint.d/10-self-signed-cert.sh
COPY docker-entrypoint.d/20-letsencrypt.sh /docker-entrypoint.d/20-letsencrypt.sh
RUN chmod +x /usr/local/bin/kege-install-certs.sh \
    /docker-entrypoint.d/10-self-signed-cert.sh \
    /docker-entrypoint.d/20-letsencrypt.sh
# >>>>>>> feature/letsencrypt-www
