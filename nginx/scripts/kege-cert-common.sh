#!/bin/sh
# Общие функции для скриптов TLS (подключается через `. /usr/local/bin/kege-cert-common.sh`).
#
# Переменные окружения (см. .env.prod.example):
#   SERVER_NAME           — адрес, по которому открывают платформу;
#   LETSENCRYPT_ENABLED   — "true", чтобы включить автоматическую выдачу сертификата;
#   LETSENCRYPT_DOMAINS   — список доменов через запятую (по умолчанию SERVER_NAME
#                           и www.SERVER_NAME, см. docker-compose.prod.yml);
#   LETSENCRYPT_EMAIL     — e-mail для регистрации в Let's Encrypt.

# Основной домен: первый из LETSENCRYPT_DOMAINS, иначе SERVER_NAME.
le_primary_domain() {
    printf '%s' "${LETSENCRYPT_DOMAINS:-${SERVER_NAME:-}}" | cut -d, -f1 | tr -d ' '
}

# Похоже ли значение на IP-адрес. Let's Encrypt не выдаёт сертификаты на IP,
# поэтому для IP автоматическая выдача отключается (остаётся самоподписанный).
le_is_ip() {
    case "$1" in
        ''|*[!0-9.]*) return 1 ;;
        *) return 0 ;;
    esac
}

# Включена ли автоматическая выдача и есть ли для неё пригодный домен.
le_enabled() {
    [ "${LETSENCRYPT_ENABLED:-false}" = "true" ] || return 1
    domain="$(le_primary_domain)"
    [ -n "$domain" ] || return 1
    le_is_ip "$domain" && return 1
    return 0
}

# Каталог выданного сертификата (симлинки на archive/).
le_live_dir() {
    printf '/etc/letsencrypt/live/%s' "$(le_primary_domain)"
}
