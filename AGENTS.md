# AGENTS.md

## Repository Overview & Layout

- **Backend (`/app`)**: FastAPI, SQLAlchemy 2 (async), Alembic, PostgreSQL 16, JWT. Entry point `app/main.py` (`app.main:app`).
- **Frontend (`/frontend`)**: Nuxt 4, Nuxt UI v4 (Tailwind CSS), Vue 3 SPA, Vitest. API calls proxied to backend in dev.
- **Monitoring (`/monitoring`)**: Grafana Alloy → Loki → Grafana. JSON logs are collected by Alloy.
- **Nginx (`/nginx`)**: Reverse proxy and SSL termination for the production stack (`docker-compose.prod.yml`).
- **Migrations (`/migrations/versions`)**: Linear Alembic chain. Head on `main` is `c9d0e1f2a3b4`.
- **Tests (`/tests`)**: 46 pytest files (plus `conftest.py`). Frontend tests live in `frontend/tests/` (`*.spec.ts`).
- **Docs (`/docs`)**: `documentation-index.md`, `business-domain.md`, `backend-architecture.md`, `api-overview.md`, `business-events.md`, `analytics-mastery.md`, `data-model.md`, `answer-types.md`, `student-submissions.md`, `media-storage.md`. Read the index first.

## Verification & Workflow Commands

### Backend (`/app`, `/tests`)

- Run all tests: `docker compose exec -T web python -m pytest -q` (or locally `pytest -q` with PostgreSQL on `POSTGRES_HOST=localhost`).
- Run a single file/function: `docker compose exec -T web python -m pytest tests/test_attempts.py -k test_submit_attempt`
- Seed database (roles + admin `admin`/`admin123`): `docker compose exec -T web python seed.py`
- Create Alembic migration: `docker compose exec web alembic revision --autogenerate -m "description"` (migrations apply automatically on `web` container start).
- Apply migrations: `docker compose exec web alembic upgrade head`
- Check chain: `docker compose exec web alembic heads`
- Test DB: `kege_test` (created automatically). Tests use `Base.metadata.create_all`, not Alembic; migrations are covered by `tests/test_migrations.py`.
- Tests need PostgreSQL: without Docker/PostgreSQL the backend suite cannot run.

### Frontend (`/frontend`)

- Command order (matches CI pipeline): `npm run lint` → `npx vue-tsc --noEmit` → `npm run test` → `npm run build`
- Dev server: `cd frontend && npm run dev` (http://localhost:3000, proxies API to `http://localhost:8000`).
- Unit/widget tests: `cd frontend && npm run test`
- TinyMCE & KaTeX static sync: copied from `node_modules` to `public/` on build/dev via `scripts/copy-tinymce.mjs` (or `npm run tinymce:sync`).
- CI: `.github/workflows/ci.yml` runs backend pytest on PostgreSQL 16 and frontend lint/typecheck/test/build.

## Docker & Workspace Quirks

- **Profile flag required**: `frontend` is defined under the `frontend` compose profile. All compose commands affecting it must include `--profile frontend` (e.g. `docker compose --profile frontend up -d --build`, `docker compose --profile frontend stop`).
- **Hot reload differences**:
  - Python source (`./app`) is live-mounted into `kege_web`; Uvicorn reloads automatically. Rebuild (`docker compose build web`) only when changing `requirements*.txt` or `Dockerfile`.
  - Frontend source is **compiled into the Docker image**. Edits inside `frontend/` require `docker compose --profile frontend build frontend`, or run `npm run dev` on the host.
- **Port 3000 collision**: host `npm run dev` conflicts with containerized `kege_frontend` on port 3000. Stop the container (`docker compose stop frontend`) first.
- **Dev stack**: backend + PostgreSQL via `docker compose up -d`; optional monitoring via `-f docker-compose.monitoring.yml`.
- **Prod stack**: `docker-compose.prod.yml` + nginx, single origin (HTTPS 443). `DOCS_ENABLED=false` disables `/docs`, `/redoc`, `/openapi.json`.

## Architecture & System Gotchas

### Application startup (`app/main.py`)

- `create_app(*, docs_enabled=None)` builds the app; `app = create_app()` for uvicorn.
- Lifespan loads subject profiles from DB (`load_profiles_from_db`), prunes the kompege cache, and starts the expired-attempt monitor.
- Expired-attempt monitor runs every 10 s, guarded by PostgreSQL advisory lock `0x4B4547455F415454` (`"KEGE_ATT"`), processes batches of 50 (max 200 per tick).
- 19 routers are registered under `/api/v1`; shared prefixes: `tasks`/`constructor`/`rubrics` on `/api/v1/tasks`, `analytics`/`analytics_mastery` on `/api/v1/analytics`. `GET /health` checks the DB.

### Configuration (`app/core/config.py`)

- `Settings(BaseSettings)` reads `.env` (UTF-8, `extra="ignore"`). `SECRET_KEY` is required.
- Important defaults: `DB_POOL_SIZE=5`, `DB_MAX_OVERFLOW=10`, `DB_LOCK_TIMEOUT_MS=5000`, `DB_STATEMENT_TIMEOUT_MS=120000`, `DB_IDLE_IN_TRANSACTION_TIMEOUT_MS=60000`, `ACCESS_TOKEN_EXPIRE_MINUTES=1440`, `MEDIA_MAX_BYTES=20971520` (20 MB), `REMOTE_FILE_CACHE_TTL_SECONDS=604800` (7 days), `WEB_CONCURRENCY=2`.
- `CORS_ORIGINS` is a comma-separated list.

### Database (`app/core/database.py`)

- `create_async_engine` with `pool_pre_ping`, pool sizing, `server_settings` (`application_name=kege-api`, `lock_timeout`, `statement_timeout`, `idle_in_transaction_session_timeout`).
- `AsyncSessionLocal` with `expire_on_commit=False`; `get_db()` yields a session and closes it.
- No autocommit: endpoints call `session.commit()` explicitly.

### Auth & authorization

- JWT via `OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")`; `sub = username`, 24 h expiry.
- `get_current_user` loads roles with `selectinload`; blocked user → `403`.
- `require_role("teacher")` allows both `teacher` and `admin`.
- Access helpers in `app/api/access.py`: `is_admin`, `teacher_subject_codes`, `has_subject`, `can_access_variant`, `can_access_student`, `can_manage_stimulus`, `can_manage_task`.
- `can_access_student`: admin OR self OR `created_by_id == current_user.id` OR student is in a group owned by the teacher. This is the main IDOR protection.
- Login throttle is **in-memory per process**: 5 failures per username / 20 per IP per 300 s, lockout 300 s. Not shared between uvicorn workers.
- Password hashing (bcrypt) runs in a `ThreadPoolExecutor` (`max(2, min(4, cpu_count))`) via `verify_password_async` / `get_password_hash_async` to avoid blocking the event loop.

### Grading (`app/core/grading.py`)

- Normal tasks = 1 primary point. Tasks 26 & 27 = 2 primary points; partial credit (1) if one of two values is correct.
- `normalize()` lowercases, collapses whitespace/tabs/newlines and literal `\n`, trims.
- Strategy registry via `@register_strategy(name)`: `exact`, `positional`, `set`, `per_value`. `scoring_config.strategy` overrides the legacy informatics path.
- Statuses: `correct`, `partial`, `incorrect`, `на_проверке`. Part 2 is always manual; Part 1 is always auto-graded, even when `submission_config.review_policy = manual` (files/code/comments are advisory only and never block the score).
- `task_max_points_for()` and `task_max_points()` are used by grading, analytics and task editing.
- Validation of `answer_type` / `answer_spec` / `scoring_config` / `key` lives in `app/schemas/answer_spec.py` (`validate_task_config`).

### Attempts & assignments

- `assignments` address exactly one target: group XOR student (bulk allows several).
- Time rules: `start_time < soft_deadline < deadline`; `soft_deadline` is advisory, `deadline` is hard.
- `POST /api/v1/attempts/start` checks target membership, `start_time`, auto-finalizes expired attempts, checks `deadline`, enforces `max_attempts`, resumes an unfinished attempt instead of creating a duplicate, and uses an advisory xact lock (`kege:attempt-start`) against concurrent starts.
- In `trainer` mode, answers from the previous attempt are copied as `incorrect` so the student can rework them; per-task `check` is allowed only in `trainer`.
- `simulation` is the “Станция КЕГЭ” mode: `POST /start` and grading behave exactly like `exam` (no trainer copying, no `/check`). Assignment responses expose `external_kim` for the station header. The station lives at `frontend/app/pages/exam/[assignmentId].vue` (no layout; registration → instruction → confirmation → activation code `1597` → exam shell → results).
- `POST /submit` is idempotent: if `finished_at` is set, the stored result is returned. Empty answers are deleted.
- `PUT /answers` saves a draft; for a finished attempt it works only with `allow_resubmit_part2` and only for Part 2 (old review is deleted, answer returns to `на_проверке`).
- `finalize_expired_attempts()` sets `finished_at = deadline` (not now) and is used by the monitor, start, attempt details and analytics.
- Solutions are never shown in `trainer` mode; `show_answers`, `show_solution`, `solution_from_attempt`, `show_review` control student visibility.

### Tasks, variants & subjects

- Subject is the main isolation boundary: a teacher sees only assigned subjects (`user_subjects`), admin sees all active. A variant's subject is immutable; tasks can only be added from the same subject.
- `is_free_response = true` means a "standalone" task with free structure (no subject-profile constraints, any answer type, custom scoring). Despite the name it is not only about Part 2. It can be used in the knowledge base and added to variants.
- Variant visibility: admin — all; teacher — public (`is_public`) + own; student — only via an attempt.
- `kb_number` is `max + 1` per subject (`app/services/numbering.py`), protected by a unique index; concurrent creation can theoretically collide.
- `app/subjects/` holds built-in profiles (`informatics`, `history`, `social_studies`) plus DB overrides (`subject_profiles`, `subject_task_settings`). Avoid branching on subject code in core logic — extend the profile/registry instead.
- Three routers share the `/api/v1/tasks` prefix (`tasks`, `constructor`, `rubrics`); FastAPI merges them by path.

### Import, media & files

- `import_kim_to_db()` checks `external_kim` before any network call; `force_refresh=True` rebuilds the variant. Tasks 19–21 (informatics) are grouped under a `Stimulus`.
- External kompege files are cached in `MEDIA_ROOT/remote-cache` with a 7-day TTL; one shared `httpx.AsyncClient` per process.
- Media uploads are validated by MIME whitelist, extension whitelist and 20 MB limit; disk names are UUID-based (path-traversal protection); active types are served as `attachment`.
- `MEDIA_STORAGE_BACKEND` selects `local` (`MEDIA_ROOT` volume) or `s3` (S3-compatible storage, e.g. Beget). `store_media`/`read_media`/`delete_media_file` are async and dispatch by `MediaAsset.storage_backend`, so old local files stay readable after switching. S3 calls use a cached boto3 client via `anyio.to_thread`. Config: `docs/media-storage.md`.
- Variant archives are built on demand; access is checked against the variant.

### Logging & business events

- JSON logs via `app/core/logging.py` + `app/core/logging_config.json`, passed to uvicorn with `--log-config`; Alloy → Loki → Grafana.
- `log_event("event_name", "description", key=value, ...)` in `app/core/business_log.py` writes structured business events (`attempt_submitted`, `kim_imported`, `review_completed`, etc.). Full list in `docs/business-domain.md` §11.2.

## Conventions

- Docstrings and user-facing API messages are in Russian; keep it that way.
- New endpoint → new test file or extend an existing one under `tests/`.
- New model → Alembic migration → update `docs/data-model.md`.
- New answer type → `app/schemas/answer_spec.py` → frontend input component → update `docs/answer-types.md`.
- New grading strategy → `@register_strategy` in `app/core/grading.py` → test in `tests/test_grading_strategies.py`.
- Time in the DB is **naive UTC** (`datetime.utcnow`). Frontend converts via `frontend/app/utils/datetime.ts`; any new client must do the same.

## Branches & Releases

- `main` — release `v0.20.0` (длительность экзамена в назначении, переход из аналитики к проверке, станция КЕГЭ: полноэкранный режим, «Очистить» и вертикальный список заданий), head migration `c9d0e1f2a3b4`.
- `tutor-cabinet-phase-1` — tutor cabinet phase 1 (API, schemas, 7 new tables, migration `d1a2b3c4e5f6`, draft `docs/tutor-cabinet.md`). **Not merged into `main`.** Documented as the next stage.
- Keep `v0.20.0` on `main`.

## Known Limitations

- Naive UTC in the DB; no timezone column.
- Login throttle is per process (no Redis).
- No background queue: KIM import and heavy analytics run inside the HTTP request.
- `kb_number` is a counter, not a sequence.
- `models.py` is a single ~930-line module.
- No task versioning, no analytics cache, no rate limit outside login, no notifications.
- `editor.md` and `llms*.txt` are third-party/service files, not project documentation.
