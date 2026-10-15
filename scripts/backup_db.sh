#!/bin/sh
# Резервное копирование БД KEGE (pg_dump) с ротацией старых дампов.
#
# Запускается отдельным сервисом `db_backup` в docker-compose.prod.yml:
# раз в BACKUP_INTERVAL_SECONDS снимает дамп в каталог BACKUP_DIR (./backups)
# и удаляет копии старше BACKUP_RETENTION_DAYS дней.
#
# Восстановление из дампа (пример):
#   docker compose -f docker-compose.prod.yml exec -T db \
#     pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists \
#     < backups/kege_20260101T030000Z.dump
set -eu

: "${POSTGRES_HOST:=db}"
: "${POSTGRES_USER:=postgres}"
: "${POSTGRES_DB:=kege}"
: "${BACKUP_DIR:=/backups}"
: "${BACKUP_RETENTION_DAYS:=14}"
: "${BACKUP_INTERVAL_SECONDS:=86400}"

export PGPASSWORD="${POSTGRES_PASSWORD:-}"

mkdir -p "$BACKUP_DIR"

echo "[backup] старт: хост=$POSTGRES_HOST база=$POSTGRES_DB каталог=$BACKUP_DIR" \
     "интервал=${BACKUP_INTERVAL_SECONDS}c хранение=${BACKUP_RETENTION_DAYS}д"

while true; do
    ts="$(date -u +%Y%m%dT%H%M%SZ)"
    file="$BACKUP_DIR/kege_${ts}.dump"
    echo "[backup] $(date -u +%FT%TZ) снимаю дамп: $file"

    if pg_dump -h "$POSTGRES_HOST" -U "$POSTGRES_USER" -d "$POSTGRES_DB" -F c -f "$file"; then
        echo "[backup] $(date -u +%FT%TZ) дамп готов: $file ($(wc -c < "$file") байт)"
    else
        echo "[backup] $(date -u +%FT%TZ) ОШИБКА: pg_dump не смог снять дамп" >&2
        rm -f "$file"
    fi

    # Ротация: удаляем дампы старше BACKUP_RETENTION_DAYS дней.
    find "$BACKUP_DIR" -maxdepth 1 -name 'kege_*.dump' -type f \
        -mtime "+$BACKUP_RETENTION_DAYS" -print -exec rm -f {} \;

    sleep "$BACKUP_INTERVAL_SECONDS"
done
