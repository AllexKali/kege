#!/bin/sh
# Резервное копирование БД и медиа KEGE с ротацией старых дампов.
#
# Запускается отдельным сервисом `db_backup` в docker-compose.prod.yml
# (плюс дополнительно держим опцию бэкапа медиа при желании).
set -eu

: "${POSTGRES_HOST:=db}"
: "${POSTGRES_USER:=postgres}"
: "${POSTGRES_DB:=kege}"
: "${BACKUP_DIR:=/backups}"
: "${BACKUP_RETENTION_DAYS:=14}"
: "${BACKUP_INTERVAL_SECONDS:=86400}"
: "${BACKUP_MEDIA:=true}"
: "${MEDIA_ROOT:=/app/media}"
: "${MEDIA_ARCHIVE_PREFIX:=kege_media}"

export PGPASSWORD="${POSTGRES_PASSWORD:-}"

mkdir -p "$BACKUP_DIR"

echo "[backup] старт: хост=$POSTGRES_HOST база=$POSTGRES_DB каталог=$BACKUP_DIR" \
     "интервал=${BACKUP_INTERVAL_SECONDS}c хранение=${BACKUP_RETENTION_DAYS}д" \
     "media=${BACKUP_MEDIA} media_root=${MEDIA_ROOT}"

while true; do
    ts="$(date -u +%Y%m%dT%H%M%SZ)"
    file="$BACKUP_DIR/kege_${ts}.dump"
    echo "[backup] $(date -u +%FT%TZ) снимаю дамп БД: $file"

    if pg_dump -h "$POSTGRES_HOST" -U "$POSTGRES_USER" -d "$POSTGRES_DB" -F c -f "$file"; then
        echo "[backup] $(date -u +%FT%TZ) дамп готов: $file ($(wc -c < "$file") байт)"
    else
        echo "[backup] $(date -u +%FT%TZ) ОШИБКА: pg_dump не смог снять дамп" >&2
        rm -f "$file"
    fi

    if [ "${BACKUP_MEDIA}" = "true" ] && [ -d "$MEDIA_ROOT" ]; then
        media_file="$BACKUP_DIR/${MEDIA_ARCHIVE_PREFIX}_${ts}.tar.gz"
        echo "[backup] $(date -u +%FT%TZ) снимаю архив медиа: $media_file"
        if tar -czf "$media_file" --exclude='./remote-cache' -C "$MEDIA_ROOT" .; then
            echo "[backup] $(date -u +%FT%TZ) медиа-архив готов: $media_file ($(wc -c < "$media_file") байт)"
        else
            echo "[backup] $(date -u +%FT%TZ) ОШИБКА: не удалось создать архив медиа" >&2
            rm -f "$media_file"
        fi
    fi

    # Ротация: удаляем дампы и медиа-архивы старше BACKUP_RETENTION_DAYS дней.
    find "$BACKUP_DIR" -maxdepth 1 -name 'kege_*.dump' -type f \
        -mtime "+$BACKUP_RETENTION_DAYS" -print -exec rm -f {} \;
    find "$BACKUP_DIR" -maxdepth 1 -name "${MEDIA_ARCHIVE_PREFIX}_*.tar.gz" -type f \
        -mtime "+$BACKUP_RETENTION_DAYS" -print -exec rm -f {} \;

    sleep "$BACKUP_INTERVAL_SECONDS"
done
