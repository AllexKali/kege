# KEGE Platform API

Backend-платформа для проведения тренировочных вариантов ЕГЭ по информатике (КЕГЭ).
Импортирует варианты с [kompege.ru](https://kompege.ru), позволяет учителям назначать
их группам, а ученикам — проходить и получать автоматическую проверку.

Стек: **FastAPI · SQLAlchemy 2 (async) · PostgreSQL · Alembic · JWT**.

---

## Быстрый старт (Docker)

```bash
# 1. Запустить БД и приложение
docker-compose up -d

# 2. Инициализировать роли и администратора (один раз)
docker-compose exec web python seed.py

# 3. Документация API
#    Swagger UI: http://localhost:8000/docs
#    ReDoc:      http://localhost:8000/redoc
```

Администратор по умолчанию: **admin / admin123** (смените после первого входа).

---

## Эндпоинты

| Раздел | Метод и путь | Доступ | Описание |
|--------|--------------|--------|----------|
| Service | `GET /health` | все | Healthcheck (проверка БД) |
| Auth | `POST /api/v1/auth/login` | все | Вход, выдача JWT |
| Auth | `GET /api/v1/auth/me` | авторизованные | Текущий пользователь |
| Auth | `POST /api/v1/auth/change-password` | авторизованные | Смена своего пароля |
| Users | `GET /api/v1/users/` | teacher/admin | Список пользователей (`?role=&search=&limit=&offset=`) |
| Users | `GET /api/v1/users/{id}` | teacher/admin | Карточка пользователя |
| Users | `POST /api/v1/users/` | teacher/admin | Создать пользователя (пароль явно или `generate_password`+`password_policy`) |
| Users | `POST /api/v1/users/bulk` | teacher/admin | Массово создать учеников, вернуть логины и пароли |
| Users | `GET /api/v1/users/credentials` | teacher/admin | Логины и пароли учеников (`?group_id=&search=`) пока не сменили пароль |
| Users | `PATCH /api/v1/users/{id}` | teacher/admin | Сменить роль, активировать/заблокировать, сбросить пароль |
| Users | `DELETE /api/v1/users/{id}` | teacher/admin | Удалить (если нет истории) или заблокировать пользователя |
| Groups | `POST /api/v1/groups/` | teacher/admin | Создать группу |
| Groups | `GET /api/v1/groups/` | авторизованные | Свои группы |
| Groups | `GET /api/v1/groups/{id}` | участники | Детали группы со списком учеников |
| Groups | `PATCH /api/v1/groups/{id}` | teacher/admin | Переименовать группу |
| Groups | `DELETE /api/v1/groups/{id}` | teacher/admin | Удалить группу (история попыток сохраняется) |
| Groups | `POST /api/v1/groups/join` | авторизованные | Вступить по инвайт-коду |
| Groups | `POST /api/v1/groups/{id}/students` | teacher/admin | Добавить ученика (по `username` или `student_id`) |
| Groups | `DELETE /api/v1/groups/{id}/students/{sid}` | teacher/admin | Исключить ученика из группы |
| Tasks | `POST /api/v1/tasks/import/{kim_number}` | teacher/admin | Импорт варианта с kompege.ru |
| Tasks | `GET /api/v1/tasks/variants` | teacher/admin | Список импортированных вариантов |
| Tasks | `GET /api/v1/tasks/variants/{id}` | teacher/admin | Предпросмотр варианта (задачи, ответы, файлы) |
| Tasks | `DELETE /api/v1/tasks/variants/{id}` | автор/admin | Удалить вариант (`?force=true` — вместе с историей) |
| Tasks | `PATCH /api/v1/tasks/{id}` | teacher/admin | Правка задачи: ключ, текст, решение, скрытие |
| Assignments | `POST /api/v1/assignments/` | teacher/admin | Назначить вариант группе (`group_id`) **или** ученику (`student_id`); опции: `start_time`, `deadline`, `max_attempts`, `show_answers` |
| Assignments | `GET /api/v1/assignments/` | авторизованные | Свои назначения (ученик — групповые и персональные) |
| Assignments | `GET /api/v1/assignments/{id}` | участники | Карточка назначения |
| Assignments | `PATCH /api/v1/assignments/{id}` | автор/admin | Изменить `start_time`, `deadline`, `max_attempts`, `show_answers` |
| Assignments | `DELETE /api/v1/assignments/{id}` | автор/admin | Отменить назначение (история попыток сохраняется) |
| Attempts | `POST /api/v1/attempts/start` | авторизованные | Начать прохождение (проверяются время открытия, дедлайн, лимит попыток, членство) |
| Attempts | `POST /api/v1/attempts/{id}/submit` | авторизованные | Отправить ответы |
| Attempts | `GET /api/v1/attempts/` | авторизованные | История своих попыток |
| Attempts | `GET /api/v1/attempts/{id}` | владелец (после сдачи) / teacher/admin | Разбор попытки; `answers_revealed` зависит от `show_answers` назначения |
| Analytics | `GET /api/v1/analytics/assignments/{id}` | teacher/admin | Сводка по назначению |
| Analytics | `GET /api/v1/analytics/students/{id}` | teacher/admin; ученик — себе | Успеваемость ученика |
| Analytics | `GET /api/v1/analytics/groups/{id}/tasks-stats` | teacher/admin | Срез по номерам заданий |
| Analytics | `GET /api/v1/analytics/attempts/{id}/details` | teacher/admin | Разбор попытки |
| Files | `GET /api/v1/files/{file_id}` | авторизованные | Скачать файл задачи |

---

## Политика ролей и регистрация

Самостоятельной регистрации в системе **нет**. Пользователей создаёт только авторизованный
персонал через `POST /api/v1/users/`:

| Кто создаёт | Кого может создать |
|-------------|--------------------|
| Учитель (`teacher`) | только учеников (`student`) |
| Супер-администратор (`admin`) | учеников (`student`) и учителей (`teacher`) |

Ученики (`student`) не могут создавать пользователей вообще. Попытка учителя создать
учителя или администратора возвращает `403` (защита от эскалации прав).

### Пароли учеников
- Учитель задаёт пароль вручную **или** просит сгенерировать:
  `POST /api/v1/users/` с `generate_password: true` и `password_policy`
  (`length`, `digits`, `lowercase`, `uppercase`, `symbols`).
- Массовое создание: `POST /api/v1/users/bulk` — сразу возвращает логины и пароли.
- Пока ученик **не сменил пароль сам**, учитель может получить список логинов и
  паролей своих учеников: `GET /api/v1/users/credentials?group_id=...`.
- Как только ученик меняет пароль (`POST /api/v1/auth/change-password`), сохранённый
  изначальный пароль стирается (`null`). Учитель может **сбросить** пароль через
  `PATCH /api/v1/users/{id}` — новый пароль снова становится доступным для передачи.

> Хранение изначального пароля в открытом виде (`users.initial_password`) — сознательный
> компромисс ради требования «учитель передаёт ученику логин и пароль». Он обнуляется
> при первой самостоятельной смене пароля.

---

## Тесты

Автотесты на **pytest** покрывают все эндпоинты (позитивные и негативные сценарии,
проверка прав доступа). Сетевые вызовы к kompege.ru замоканы, тесты используют
отдельную БД `kege_test`.

```bash
# Установить dev-зависимости (один раз)
docker-compose exec web pip install -r requirements-dev.txt

# Запустить все тесты
docker-compose exec web python -m pytest -q
```

Результат: `148 passed`.

---

## Разработка

- Исходники примонтированы в контейнер — правки подхватываются автоматически (`--reload`).
- `POSTGRES_HOST=db` внутри Docker, `localhost` снаружи.
- Миграции: `docker-compose exec web alembic revision --autogenerate -m "..."` затем `alembic upgrade head`.

Структура:

```
app/
├── core/        # config, database, security
├── models/      # SQLAlchemy-модели
├── schemas/     # Pydantic-схемы (частично)
├── services/    # бизнес-логика (импорт КИМ, файлы)
├── api/         # роутеры FastAPI
└── main.py
tests/           # pytest
```
