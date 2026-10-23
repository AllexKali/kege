# nginx для продакшн-стека KEGE: HTTPS-реверс-прокси перед frontend и backend.
#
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
