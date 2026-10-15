#!/bin/sh
# Генерирует самоподписанный TLS-сертификат, если настоящий ещё не подложен.
#
# Каталог /etc/nginx/certs примонтирован с хоста (./nginx/certs). Чтобы
# использовать настоящий сертификат, положите туда fullchain.pem и privkey.pem —
# скрипт их не тронет.
set -eu

CERT_DIR="/etc/nginx/certs"
CERT_FILE="${CERT_DIR}/fullchain.pem"
KEY_FILE="${CERT_DIR}/privkey.pem"
SERVER_NAME="${SERVER_NAME:-localhost}"

# Если имён несколько (через запятую/пробел) — берём первое.
NAME="$(printf '%s' "$SERVER_NAME" | tr ',' ' ' | awk '{print $1}')"

if [ -s "$CERT_FILE" ] && [ -s "$KEY_FILE" ]; then
    echo "[nginx-cert] использую существующий сертификат из ${CERT_DIR}"
    exit 0
fi

mkdir -p "$CERT_DIR"
echo "[nginx-cert] сертификат не найден — генерирую самоподписанный для '${NAME}'"

openssl req -x509 -nodes -newkey rsa:2048 -days 825 \
    -keyout "$KEY_FILE" \
    -out "$CERT_FILE" \
    -subj "/CN=${NAME}" \
    -addext "subjectAltName=DNS:${NAME},DNS:localhost,IP:127.0.0.1"

chmod 600 "$KEY_FILE"
chmod 644 "$CERT_FILE"
echo "[nginx-cert] готово: ${CERT_FILE}"
