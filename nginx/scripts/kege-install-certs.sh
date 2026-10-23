#!/bin/sh
# Копирует выданный Let's Encrypt сертификат в /etc/nginx/certs и перезагружает nginx.
#
# /etc/nginx/certs — bind-mount с хоста (./nginx/certs), поэтому копия переживает
# пересоздание контейнера. Именно эти файлы читает nginx (см. conf.d/default.conf).
#
# Используется:
#   - при старте контейнера (10-self-signed-cert.sh), если сертификат уже выдан;
#   - как --deploy-hook у certbot после успешного продления.
set -eu
. /usr/local/bin/kege-cert-common.sh

LIVE="$(le_live_dir)"
CERT_DIR="/etc/nginx/certs"

if [ ! -s "$LIVE/fullchain.pem" ] || [ ! -s "$LIVE/privkey.pem" ]; then
    echo "[letsencrypt] в ${LIVE} нет сертификата — устанавливать нечего"
    exit 1
fi

mkdir -p "$CERT_DIR"
# cp -L: в live/ лежат симлинки на archive/, nginx нужны реальные файлы.
cp -L "$LIVE/fullchain.pem" "$CERT_DIR/fullchain.pem"
cp -L "$LIVE/privkey.pem" "$CERT_DIR/privkey.pem"
chmod 644 "$CERT_DIR/fullchain.pem"
chmod 600 "$CERT_DIR/privkey.pem"

echo "[letsencrypt] сертификат для $(le_primary_domain) установлен в ${CERT_DIR}"

# Перезагружаем nginx, только если он уже запущен: при первом старте контейнера
# скрипт вызывается до запуска nginx, и сертификат подхватится при старте.
if [ -s /var/run/nginx.pid ]; then
    if nginx -t; then
        nginx -s reload
        echo "[letsencrypt] nginx перезагружен с новым сертификатом"
    else
        echo "[letsencrypt] nginx -t не прошёл — перезагрузка отложена до следующего старта"
    fi
fi
