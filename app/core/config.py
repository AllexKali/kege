from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = "postgres"
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str = "kege"

    @property
    def database_url_async(self) -> str:
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    # Пул соединений SQLAlchemy. pool_pre_ping и pool_recycle переживают
    # перезапуск PostgreSQL, не отдавая приложению «мёртвые» соединения.
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10
    DB_POOL_TIMEOUT: int = 10
    DB_POOL_RECYCLE: int = 1800

    # Защита от «вечной» загрузки на уровне PostgreSQL. Если запрос ждёт
    # строковую блокировку дольше DB_LOCK_TIMEOUT_MS, он завершается ошибкой,
    # а не держит HTTP-запрос и соединение до таймаута nginx.
    # statement_timeout ограничивает отдельный SQL-запрос, а
    # idle_in_transaction_session_timeout закрывает забытые транзакции.
    DB_LOCK_TIMEOUT_MS: int = 5000
    DB_STATEMENT_TIMEOUT_MS: int = 120000
    DB_IDLE_IN_TRANSACTION_TIMEOUT_MS: int = 60000

    # Фоновое закрытие попыток, у которых истекло время окончания.
    # Обрабатываем небольшими пачками, чтобы не держать блокировки строк
    # на сотнях попыток одновременно (иначе «Завершить попытку» зависает).
    EXPIRED_ATTEMPTS_CHECK_SECONDS: int = 10
    EXPIRED_ATTEMPTS_BATCH_SIZE: int = 50
    EXPIRED_ATTEMPTS_MAX_PER_RUN: int = 200

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    # JWT Security
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440

    # Логирование SQL-запросов SQLAlchemy (шумно — включать только для отладки)
    SQL_ECHO: bool = False

    # CORS: список источников через запятую (для фронтенда)
    CORS_ORIGINS: str = (
        "http://localhost:3000,http://127.0.0.1:3000,"
        "http://localhost:3001,http://127.0.0.1:3001"
    )

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    # Интерактивная документация API (/docs, /redoc, /openapi.json).
    # В продакшене выключается (DOCS_ENABLED=false), чтобы не отдавать наружу
    # описание всех эндпоинтов.
    DOCS_ENABLED: bool = True

    # Собственное хранилище медиа (ТЗ, раздел 7): каталог в томе Docker и лимиты.
    # В dev том монтируется в ./media; в проде — отдельный том (см. DEPLOY.md).
    MEDIA_ROOT: str = "media"
    MEDIA_MAX_BYTES: int = 20 * 1024 * 1024  # 20 МБ на файл
    # Белый список типов файлов медиа (по MIME) и разрешённые расширения.
    # Кроме изображений и PDF разрешаем безопасные офисные документы и архивы:
    # они нужны для вложений к заданиям. Активное содержимое (HTML/JS/EXE)
    # по-прежнему отклоняется.
    MEDIA_ALLOWED_TYPES: str = (
        "image/png,image/jpeg,image/svg+xml,image/webp,application/pdf,"
        "text/plain,text/csv,application/rtf,"
        "application/msword,"
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document,"
        "application/vnd.ms-excel,"
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,"
        "application/vnd.ms-powerpoint,"
        "application/vnd.openxmlformats-officedocument.presentationml.presentation,"
        "application/vnd.oasis.opendocument.text,"
        "application/vnd.oasis.opendocument.spreadsheet,"
        "application/zip,application/x-zip-compressed,application/gzip"
    )
    MEDIA_ALLOWED_EXTENSIONS: str = (
        ".png,.jpg,.jpeg,.svg,.webp,.pdf,.txt,.csv,.rtf,"
        ".doc,.docx,.xls,.xlsx,.ppt,.pptx,.odt,.ods,.zip,.gz"
    )

    @property
    def media_allowed_types(self) -> set[str]:
        return {t.strip().lower() for t in self.MEDIA_ALLOWED_TYPES.split(",") if t.strip()}

    @property
    def media_allowed_extensions(self) -> set[str]:
        return {e.strip().lower() for e in self.MEDIA_ALLOWED_EXTENSIONS.split(",") if e.strip()}

    # Куда складывать медиа: ``local`` — каталог MEDIA_ROOT (том Docker),
    # ``s3`` — S3-совместимое объектное хранилище (например, Beget).
    # На сервере с небольшим диском S3 снимает нагрузку с локального тома.
    MEDIA_STORAGE_BACKEND: str = "local"

    # Параметры S3 (нужны только при MEDIA_STORAGE_BACKEND=s3).
    # URL берётся из раздела «Реквизиты доступа» панели Beget, например
    # https://s3.ru1.storage.beget.cloud
    S3_ENDPOINT_URL: str = ""
    # Регион для подписи SigV4. У Beget ru1 — ru-1; если хранилище отвечает
    # ошибкой подписи (SignatureDoesNotMatch), уточните регион в панели.
    S3_REGION: str = "ru-1"
    S3_BUCKET: str = ""
    S3_ACCESS_KEY: str = ""
    S3_SECRET_KEY: str = ""
    # Префикс ключей внутри бакета: media/<uuid>.<ext>.
    S3_PREFIX: str = "media"
    # Не используется при закрытой раздаче через API; зарезервировано для
    # будущего CDN/presigned URL и не должно включаться без отдельной проверки
    # политики доступа бакета.
    S3_PUBLIC_BASE_URL: str = ""
    # path — имя бакета в пути URL (вариант Beget по умолчанию),
    # virtual — имя бакета в hostname (virtual-hosted style).
    S3_ADDRESSING_STYLE: str = "path"

    @property
    def media_storage_backend(self) -> str:
        return (self.MEDIA_STORAGE_BACKEND or "local").strip().lower()

    @property
    def s3_storage_enabled(self) -> bool:
        return self.media_storage_backend == "s3"

    # Кэш файлов, которые скачиваются с kompege.ru по запросу ученика.
    # Раньше каждый показ задания заново тянул файл с внешнего сайта: медленно и
    # зависимо от доступности kompege.ru. Теперь содержимое кладётся на диск
    # (том kege_media) и переиспользуется REMOTE_FILE_CACHE_TTL_SECONDS.
    REMOTE_FILE_CACHE_ENABLED: bool = True
    REMOTE_FILE_CACHE_TTL_SECONDS: int = 7 * 24 * 60 * 60

    # Защита от перебора паролей на /api/v1/auth/login.
    # После LOGIN_MAX_ATTEMPTS неудач за окно LOGIN_WINDOW_SECONDS логин
    # блокируется на LOGIN_LOCKOUT_SECONDS. Отдельный, более мягкий порог — по IP
    # (за одним адресом/NAT может сидеть много учеников).
    LOGIN_PROTECTION_ENABLED: bool = True
    LOGIN_MAX_ATTEMPTS: int = 5
    LOGIN_IP_MAX_ATTEMPTS: int = 20
    LOGIN_WINDOW_SECONDS: int = 300
    LOGIN_LOCKOUT_SECONDS: int = 300


settings = Settings()
