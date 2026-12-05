# Deployment Guide: Lanes

Three ways to run Lanes, from the quickest to production. Every command below runs from the repository root unless
it says otherwise.

## 1. Local (Windows, macOS, Linux)

Requirements: Python 3.11 or newer.

```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate      macOS and Linux:  . .venv/bin/activate
pip install -r requirements-dev.txt
cd src
python serve.py                  # Waitress, http://localhost:5000 (--port to change it)
# flask --app wsgi run --debug   # Flask's development server with automatic reloading, slower
```

The helper scripts `deployment/setup_windows.ps1` and `deployment/setup_unix.sh` create the virtual environment,
install the packages and copy `deployment/.env.example` to `.env`.

The database starts empty: open the site and register the first account (it becomes the system administrator),
then create projects and add teammates who have registered. For a demonstration, fill the empty database with the
sample projects and accounts instead: `flask --app wsgi load-sample-data` inside `src/` (see
[database/README.md](database/README.md)).

The SQLite database is `src/instance/lanes.db`. `flask --app wsgi reset-db` (inside `src/`) deletes all data, so it
asks for confirmation first; `--yes` answers it in scripts, and without a terminal and without `--yes` it changes
nothing.

## 2. Docker (production-like, with PostgreSQL)

Production refuses a missing secret key and every key published in the repository, so generate one first.

macOS and Linux:

```bash
export SECRET_KEY="$(python3 -c "import secrets; print(secrets.token_hex(32))")"
docker compose -f deployment/docker-compose.yml up --build --wait
docker compose -f deployment/docker-compose.yml exec web flask --app wsgi load-sample-data   # optional demo data
```

Windows (PowerShell):

```powershell
$env:SECRET_KEY = python -c "import secrets; print(secrets.token_hex(32))"
docker compose -f deployment/docker-compose.yml up --build --wait
```

Open <http://localhost:8000>. `--wait` returns once both services report healthy: PostgreSQL accepts connections
and the app answers `GET /healthz` with `{"status": "ok"}`. Every compose command needs `SECRET_KEY` in the
environment, `down` included. `docker compose -f deployment/docker-compose.yml down -v` also deletes the database
volume.

The image alone, with a SQLite database inside the container (the volume keeps it):

```bash
docker build -f deployment/Dockerfile -t lanes .
docker run -d -p 8000:8000 -e SECRET_KEY -e LANES_INSECURE_COOKIES=1 -v lanes-data:/app/src/instance lanes
```

The image (`python:3.12-slim`, runtime packages only) runs Gunicorn as the unprivileged user `lanes`. The code
belongs to root; the app can write only to `/app/src/instance`, the folder of the SQLite fallback. Gunicorn's
`on_starting` hook (`deployment/gunicorn.conf.py`) creates the tables once, in the master process, before the
workers start. The image's `HEALTHCHECK` calls `/healthz` with Python's urllib, as slim images have no curl.

`LANES_INSECURE_COOKIES=1` is needed only because these local runs use plain HTTP; never set it behind a real
domain.

## 3. Cloud (Render.com)

1. Push the repository to GitHub.
2. In Render choose **New › Blueprint**, select the repository and point it at `deployment/render.yaml` (or copy
   that file to the repository root).
3. Render creates a PostgreSQL 16 database and a Docker web service, generates `SECRET_KEY` and serves the app over
   HTTPS. Gunicorn creates the tables when the service first starts and, on every later start, adds what a newer
   version of the models needs (tables, columns, indexes) while keeping the data.

## Database

Creating and upgrading the schema (`init-db`), the generated SQL files (`dump-schema`), the sample data
(`load-sample-data`) and starting over (`reset-db`) are described in [database/README.md](database/README.md).

## Configuration (environment variables)

| Variable | Default | Read by | Purpose |
|----------|---------|---------|---------|
| `APP_ENV` | `development` | app | `development`, `production` or `testing` |
| `SECRET_KEY` | a fixed development key | app | **Required in production**: at least 32 random characters, not a key from the repository. Signs sessions, remember-me cookies and CSRF tokens |
| `DATABASE_URL` | SQLite file `src/instance/lanes.db` | app | PostgreSQL URL in production (`postgres://…` is accepted) |
| `LANES_INSECURE_COOKIES` | unset (secure cookies) | app | `1` only to try production locally over plain HTTP (Docker, `serve.py`) |
| `PORT` | `8000` | Gunicorn | Port to listen on (Render sets it); `serve.py` takes `--port` instead |
| `WEB_CONCURRENCY` | 2 × CPUs + 1, at most 4 | Gunicorn | Worker processes |
| `GUNICORN_THREADS` | `2` | Gunicorn | Threads per worker |
| `LOG_LEVEL` | `info` | Gunicorn | Gunicorn's log level |
| `TEST_DATABASE_URL` | unset: SQLite in memory | tests | Run the test suite on this database, which every test empties (e.g. PostgreSQL) |
| `LANES_REQUIRE_BROWSER` | unset | tests | `1` fails the browser tests instead of skipping them when Playwright or a browser is missing (CI) |

A `.env` file in the repository root or in `src/` (start from [`.env.example`](.env.example)) sets these for the
app, `serve.py`, the `flask` commands and Gunicorn; variables already set in the environment take precedence. An
empty value counts as unset, except for `APP_ENV`: an empty or unknown `APP_ENV` stops the application with an
error, so that a mistyped production setting never starts in development mode. The tests read only the environment,
never `.env`.

## Continuous integration

`.github/workflows/ci.yml` runs on every push and every pull request, and on demand from the Actions tab, on an
Ubuntu 24.04 runner with Python 3.12:

1. **Tests and coverage** (SQLite): the whole suite, browser tests included (Playwright with Chromium). It fails
   below 85 % line coverage overall or below 80 % for the controllers and repositories, and publishes both coverage
   tables in the run summary and the reports as artifacts.
2. **Tests on PostgreSQL**: the same suite on a `postgres:16-alpine` service, through `TEST_DATABASE_URL`.
3. **Docker** (after both): builds the image, checks that it does not run as root, smoke-tests the container on its
   own (SQLite) and waits until Docker reports it healthy through the image's `HEALTHCHECK`, then smoke-tests the
   compose stack (PostgreSQL) after loading the sample data into it.

The same checks locally:

```bash
python -m pytest --cov=src --cov-report=term-missing --cov-fail-under=85
python -m coverage report --include="src/controllers/*,src/repositories/*" --fail-under=80
TEST_DATABASE_URL=postgresql://lanes:lanes@localhost:5432/lanes_test python -m pytest   # a database the tests may wipe
python deployment/smoke_test.py http://localhost:8000    # any running deployment, e.g. python src/serve.py --port 8000
```

On Windows, `requirements.txt` leaves out the PostgreSQL driver and Gunicorn (Gunicorn does not run on Windows);
install the driver with `pip install "psycopg[binary]"` before testing against PostgreSQL.

The smoke test uses only Python's standard library. It waits for `/healthz`, then goes through registration, a new
project, a task due today, the JSON API (reading and moving the task), Home opened in four tabs at once (exactly one
due-date reminder), the CSV export and sign-out: 10 checks. The server must accept cookies over plain HTTP, so run
production with `LANES_INSECURE_COOKIES=1` for it. On 5 December 2026 all 10 checks passed against `src/serve.py`
in production mode, on SQLite and on PostgreSQL 16 after `load-sample-data`.

## Sessions

- A session ends after 8 hours without activity. "Keep me signed in" adds a remember-me cookie that the browser
  keeps for 14 days (`REMEMBER_COOKIE_DURATION`). Both carry the user's session version and the time of the sign-in:
  signing out, changing the password or being deactivated ends every session of that user at once, on every device,
  copies included, and the server refuses any sign-in older than `REMEMBER_COOKIE_DURATION`, also from a copied
  cookie that a browser would have dropped.
- Upgrading an installation from before session versions: the start-up schema step (or `flask --app wsgi init-db`)
  adds the `users.session_version` column, and every user signs in again once.

## Data integrity under concurrent requests

- Changes to a board (new tasks, moves, archiving, task edits, stage changes) first take a write lock on their
  project: `SELECT ... FOR NO KEY UPDATE` on PostgreSQL, the database write lock on SQLite. Simultaneous requests
  therefore never hand out one task code twice, overfill a WIP limit, duplicate a stage name or mark two done
  stages, with any number of Gunicorn workers.
- The database guarantees the same with unique indexes: `uq_tasks_project_number` (task codes),
  `uq_stages_project_name` (stage names, ignoring case) and `uq_stages_one_done` (one done stage per project).
  `uq_notifications_one_reminder` keeps one due-date reminder per user and task, also when Home opens in several
  tabs at once: the reminder is inserted with `INSERT ... ON CONFLICT DO NOTHING`, so the slower tab adds nothing.
- Upgrading: the start-up schema step (or `flask --app wsgi init-db`) adds the columns and indexes that a newer
  version needs. If rows written by an older version break a unique index (for example two tasks with the same
  code), that index is skipped with a warning in the log naming it; correct those rows and start again to create
  it. Duplicate due-date reminders from older versions can be deleted with (SQLite and PostgreSQL):
  `DELETE FROM notifications WHERE kind = 'due_soon' AND id NOT IN (SELECT MIN(id) FROM notifications WHERE kind = 'due_soon' GROUP BY user_id, task_id);`

## Security headers and logs

- Every response carries a Content-Security-Policy with a new nonce per request, plus `X-Content-Type-Options`,
  `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy` and `Cross-Origin-Opener-Policy`.
  `Strict-Transport-Security` is sent only when cookies are `Secure` (production without `LANES_INSECURE_COOKIES`).
- Database errors are logged without the values being written: SQLAlchemy leaves out the statement's parameters,
  and a PostgreSQL integrity error keeps only its primary message, as its DETAIL line repeats the row (e-mail,
  password hash).

## Production checklist

- [ ] `SECRET_KEY` set to a long random value (the app refuses to start in production without one)
- [ ] `DATABASE_URL` points to PostgreSQL with backups enabled
- [ ] HTTPS enabled by the platform (cookies are `Secure` in production)
- [ ] `GET /healthz` returns 200 (the tables were created at start-up)
- [ ] First account registered (it becomes the system administrator); no sample data on a public site
