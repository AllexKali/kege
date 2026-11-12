# AGENTS.md

## Repository Overview & Layout
- **Backend (`/app`)**: FastAPI, SQLAlchemy 2 (async), Alembic, PostgreSQL, JWT.
- **Frontend (`/frontend`)**: Nuxt 4, Nuxt UI v4 (Tailwind CSS), Vue 3 SPA, Vitest.
- **Monitoring (`/monitoring`)**: Loki, Grafana, Alloy.
- **Nginx (`/nginx`)**: Reverse proxy & SSL termination for production stack (`docker-compose.prod.yml`).

## Verification & Workflow Commands

### Backend (`/app`, `/tests`)
- Run all tests: `docker compose exec -T web python -m pytest -q` (or locally `pytest -q` with PostgreSQL on `POSTGRES_HOST=localhost`).
- Run a single test file/function: `docker compose exec -T web python -m pytest tests/test_attempts.py -k test_submit_attempt`
- Seed database (admin `admin`/`admin123`): `docker compose exec -T web python seed.py`
- Create Alembic migration: `docker compose exec web alembic revision --autogenerate -m "description"` (migrations apply automatically on `web` container start).

### Frontend (`/frontend`)
- Command order (matches CI pipeline): `npm run lint` -> `npx vue-tsc --noEmit` -> `npm run test` -> `npm run build`
- Dev server: `cd frontend && npm run dev` (http://localhost:3000, proxies API calls to `http://localhost:8000`).
- Run unit/widget tests: `cd frontend && npm run test`
- TinyMCE & KaTeX static sync: Copied from `node_modules` to `public/` on build/dev via `scripts/copy-tinymce.mjs` (or manually via `npm run tinymce:sync`).

## Docker & Workspace Quirks

- **Profile flag required**: `frontend` is defined under the `frontend` compose profile. All compose commands affecting the frontend container must include `--profile frontend` (e.g. `docker compose --profile frontend up -d --build`, `docker compose --profile frontend stop`).
- **Hot reload differences**:
  - Python source (`./app`) is live-mounted into `kege_web`; Uvicorn reloads automatically. Rebuild image (`docker compose build web`) only when changing `requirements*.txt` or `Dockerfile`.
  - Frontend source is **compiled into the Docker image**. Code edits inside `frontend/` require `docker compose --profile frontend build frontend` to update the container, or running `npm run dev` directly on host.
- **Port 3000 collision**: Running `npm run dev` on host conflicts with containerized `kege_frontend` on port 3000. Stop container (`docker compose stop frontend`) before starting host dev server.

## Architecture & System Gotchas

- **Password Hashing Threading**: Password hashing (`bcrypt`) is offloaded to a thread pool in `app/core/security.py` to prevent event-loop starvation during bulk account creation/login.
- **Grading Logic (`app/core/grading.py`)**:
  - Normal tasks = 1 primary point. Tasks 26 & 27 = 2 primary points (partial credit if one of two numbers is correct).
  - Answers for Tasks 25–27 normalize spaces, tab characters, and literal `\n` to a single space.
- **Database Lock Timeouts**: PostgreSQL transactions use `lock_timeout=5s`. Expired assignment auto-finalization cleans up attempts in batches of 50 using Postgres advisory locks (`SKIP LOCKED`) to avoid hanging backend workers.
- **Kompege API & Media Cache**: External task files downloaded from `kompege.ru` are cached locally in volume `kege_media` (7-day TTL).
- **Production Environment (`docker-compose.prod.yml`)**: Interactive OpenAPI docs (`/docs`) are disabled (`DOCS_ENABLED=false`). Nginx serves frontend and backend under a single origin (HTTPS 443). Frontend API URL (`NUXT_PUBLIC_API_BASE`) is baked at build time; changing it requires rebuilding the `frontend` container.
