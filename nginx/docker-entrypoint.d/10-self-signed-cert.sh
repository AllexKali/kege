#!/bin/sh
# Готовит TLS-сертификат для nginx ДО его старта.
#
# Порядок:
#   1. Если включён Let's Encrypt и сертификат уже выдан — копирует его в
#      /etc/nginx/certs (актуально после пересоздания контейнера).
#   2. Иначе, если сертификата нет, генерирует самоподписанный, чтобы nginx смог
#      подняться и отдать ACME-челлендж для Let's Encrypt.
#
# Настоящий сертификат, положенный руками в ./nginx/certs (fullchain.pem +
# privkey.pem), скрипт не трогает.
set -eu
. /usr/local/bin/kege-cert-common.sh

CERT_DIR="/etc/nginx/certs"
CERT_FILE="${CERT_DIR}/fullchain.pem"
KEY_FILE="${CERT_DIR}/privkey.pem"
SERVER_NAME="${SERVER_NAME:-localhost}"

mkdir -p "$CERT_DIR"

# Выданный Let's Encrypt сертификат важнее самоподписанного.
if le_enabled && [ -s "$(le_live_dir)/fullchain.pem" ] && [ -s "$(le_live_dir)/privkey.pem" ]; then
    echo "[nginx-cert] найден сертификат Let's Encrypt — использую его"
    /usr/local/bin/kege-install-certs.sh || true
    exit 0
fi

if [ -s "$CERT_FILE" ] && [ -s "$KEY_FILE" ]; then
    echo "[nginx-cert] использую существующий сертификат из ${CERT_DIR}"
    exit 0
fi

# Если имён несколько (через запятую/пробел) — берём первое.
NAME="$(printf '%s' "$SERVER_NAME" | tr ',' ' ' | awk '{print $1}')"

# SAN обязателен: современные браузеры игнорируют CN и смотрят только на SAN.
# Для домена сразу включаем www, чтобы редирект www → apex работал без предупреждений.
case "$NAME" in
    ''|*[!0-9.]*)
        SAN="DNS:${NAME},DNS:www.${NAME},DNS:localhost,IP:127.0.0.1"
        ;;
    *)
        SAN="IP:${NAME},IP:127.0.0.1,DNS:localhost"
        ;;
esac

echo "[nginx-cert] сертификат не найден — генерирую самоподписанный для '${NAME}'"
openssl req -x509 -nodes -newkey rsa:2048 -days 825 \
    -keyout "$KEY_FILE" \
    -out "$CERT_FILE" \
    -subj "/CN=${NAME}" \
    -addext "subjectAltName=${SAN}"

chmod 600 "$KEY_FILE"
chmod 644 "$CERT_FILE"
echo "[nginx-cert] готово: ${CERT_FILE}"
