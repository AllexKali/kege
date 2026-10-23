#!/bin/sh
# Автоматическая выдача и продление сертификата Let's Encrypt (HTTP-01, webroot).
#
# Работает в фоне, чтобы не задерживать старт nginx: nginx сразу поднимается и
# отдаёт ACME-челлендж из /var/www/certbot, certbot получает сертификат, копирует
# его в /etc/nginx/certs (kege-install-certs.sh) и перезагружает nginx.
#
# Требования: домен из LETSENCRYPT_DOMAINS резолвится в этот сервер, снаружи
# открыт порт 80 (HTTP_PORT=80), у сервера есть доступ в интернет к ACME.
set -u
. /usr/local/bin/kege-cert-common.sh

if ! le_enabled; then
    if [ "${LETSENCRYPT_ENABLED:-false}" = "true" ]; then
        echo "[letsencrypt] пропуск: домен '$(le_primary_domain)' пустой или является IP-адресом"
    else
        echo "[letsencrypt] выключен (LETSENCRYPT_ENABLED != true) — остаётся самоподписанный сертификат"
    fi
    exit 0
fi

WEBROOT=/var/www/certbot
PRIMARY="$(le_primary_domain)"
DOMAINS="${LETSENCRYPT_DOMAINS:-${SERVER_NAME}}"
RETRY_SECONDS="${LETSENCRYPT_RETRY_SECONDS:-3600}"

# Аргументы certbot. Домены — обычные hostname'ы, поэтому разбиение по пробелам
# безопасно (кавычки вокруг $DOMAIN_ARGS ниже намеренно не ставятся).
DOMAIN_ARGS=""
for d in $(printf '%s' "$DOMAINS" | tr ',' ' '); do
    [ -n "$d" ] && DOMAIN_ARGS="$DOMAIN_ARGS -d $d"
done

if [ -n "${LETSENCRYPT_EMAIL:-}" ]; then
    EMAIL_ARGS="--email ${LETSENCRYPT_EMAIL}"
else
    echo "[letsencrypt] LETSENCRYPT_EMAIL не задан — регистрируюсь без e-mail"
    EMAIL_ARGS="--register-unsafely-without-email"
fi

STAGING_ARGS=""
if [ "${LETSENCRYPT_STAGING:-false}" = "true" ]; then
    STAGING_ARGS="--staging"
    echo "[letsencrypt] включён тестовый CA (сертификат будет НЕдоверенным)"
fi

mkdir -p "$WEBROOT"

(
    # Даём nginx время запуститься: без него ACME не сможет прочитать челлендж.
    i=0
    while [ "$i" -lt 60 ] && [ ! -s /var/run/nginx.pid ]; do
        sleep 2
        i=$((i + 1))
    done

    # shellcheck disable=SC2086
    get_cert() {
        certbot certonly --webroot -w "$WEBROOT" --cert-name "$PRIMARY" \
            $DOMAIN_ARGS $EMAIL_ARGS $STAGING_ARGS \
            --agree-tos --non-interactive --keep-until-expiring --expand
    }

    until get_cert; do
        echo "[letsencrypt] не удалось получить сертификат — повтор через ${RETRY_SECONDS}s"
        sleep "$RETRY_SECONDS"
    done

    /usr/local/bin/kege-install-certs.sh || true

    # Продление: certbot сам решает, пора ли (обычно за 30 дней до истечения).
    while :; do
        sleep 43200
        certbot renew --webroot -w "$WEBROOT" --quiet --no-random-sleep-on-renew \
            --deploy-hook /usr/local/bin/kege-install-certs.sh \
            || echo "[letsencrypt] renew завершился с ошибкой — следующая попытка через 12 часов"
    done
) &

echo "[letsencrypt] выдача/продление сертификата для ${DOMAINS} запущены в фоне"
