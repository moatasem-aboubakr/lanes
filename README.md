# Lanes: Team Task and Kanban Management Board

Lanes is a web application for small project teams. Each project has a shared Kanban board: members create tasks,
give them assignees, due dates, priorities and story-point estimates, and move them through stages that the team
defines (To Do, In Progress and Done to start with), each with an optional work-in-progress (WIP) limit. Tasks
carry checklists and comments with @mentions. Every significant change is recorded in the project's activity log,
and the people concerned receive in-app notifications.

Course project for CSAI 203 Introduction to Software Engineering, Fall 2026, School of Computational Sciences and
Artificial Intelligence, Zewail City of Science, Technology and Innovation. The application is written in Python
with Flask and follows the Model-View-Controller (MVC) pattern.

## Team members

| Name | University ID |
|---|---|
| Amir Essam | 202401724 |
| Moatasem Elgharbawy (Representative) | 202400993 |
| Ahmed Ezzat | 202402481 |

## Features

The SRS (version 2.0) defines 27 functional requirements in five groups and six non-functional requirements.

| Group | Requirements | What users can do |
|---|---|---|
| A. Accounts and access | FR-01 to FR-06 | Register, sign in (locked for 5 minutes after 5 failed attempts; "Keep me signed in" for 14 days), edit the profile and password, create, edit, archive and delete projects, add members with the roles Viewer, Member or Admin (the creator is the Owner); every action is checked against the role on the server |
| B. Board configuration | FR-07 to FR-09 | Add, rename, reorder and delete stages, choose the done stage, set WIP limits from 1 to 99, manage coloured labels |
| C. Tasks | FR-10 to FR-16 | Create, edit, archive and delete tasks, drag them within and between stages (or use the Stage field and the Top, Up, Down and Bottom buttons without a mouse), assign members, set due dates (overdue and due-soon states), keep checklists, comment with @mentions |
| D. Visibility and insight | FR-17 to FR-22 | Project activity log with filters, board filters and global search, My Tasks, an Inbox of notifications with due-date reminders, Insights with charts and CSV export, system administration of accounts |
| E. Planning and personalisation (SRS v2.0) | FR-23 to FR-27 | Story-point estimates, duplicating a task, editing one's own comments, choosing which notifications to receive, sorting the board by priority, due date or last update |

| NFR | Quality | Criterion (SRS 3.4) |
|---|---|---|
| NFR-01 | Performance | Every page under 2 s and a drag-and-drop move under 0.5 s with 200 tasks |
| NFR-02 | Security | Salted scrypt password hashes, CSRF tokens, role checks on the server, escaped output, account lockout |
| NFR-03 | Usability | Works from 360 px phones to desktops, keyboard operable, light and dark themes |
| NFR-04 | Reliability | No unhandled errors, friendly error pages and JSON errors, consistent board order |
| NFR-05 | Maintainability | Strict MVC with a service layer, service-layer line coverage of at least 85 % |
| NFR-06 | Portability | Set up in at most 10 minutes; `GET /healthz` answers `{"status": "ok"}` |

The database starts empty. For a demonstration, one command loads two sample projects and four accounts
(see [Sample data](#sample-data)).

## Architecture

Lanes is a monolithic Flask application in layers. A request goes from a controller to a service, which applies the
business rules and reads and writes data through the repositories; the controller then renders a view or returns
JSON.

```text
src/
├── app.py           create_app(config_name): the application factory
├── config.py        Development, Production and Testing configurations, chosen by APP_ENV
├── controllers/     C: seven Flask blueprints (auth, dashboard, projects, tasks, api, profile, admin)
├── views/           V: Jinja2 templates
├── models/          M: SQLAlchemy entities (User, Project, Membership, Stage, Label, Task, Subtask, Comment,
│                       ActivityLog, Notification)
├── services/        business rules, role-based permissions, event bus, password hasher, board sorting
├── repositories/    the only code that queries the database, and the unit of work (transaction())
├── static/          css/app.css (light and dark themes), js/app.js, js/board.js (drag-and-drop)
├── cli.py           flask commands: init-db, reset-db, dump-schema, load-sample-data
├── extensions.py    the shared SQLAlchemy object
├── serve.py         runs the app with Waitress (Windows, macOS, Linux)
└── wsgi.py          WSGI entry point for Gunicorn and flask run
```

Design patterns in the code: Application Factory (`src/app.py`), Blueprints (`src/controllers/`), Repository with a
unit of work (`src/repositories/`), Observer for the activity log and notifications (`src/services/events.py`),
Adapter around Werkzeug's password hashing (`src/services/password_hasher.py`) and Strategy for the board's sort
orders (`src/services/board_sorting.py`). The Design Document explains each of them with UML diagrams.

## Repository structure

| Path | Contents |
|---|---|
| `src/` | Application source code (MVC, see above) |
| `tests/` | Automated pytest suite (21 test modules and `conftest.py`), the manual test report and the latest test run |
| `deployment/` | Dockerfile, docker-compose (with PostgreSQL), Gunicorn settings, Render blueprint, `.env.example`, setup scripts, smoke test, deployment guide; `database/` holds the SQL schemas and the sample data |
| `docs/` | SRS, Design Document, Final Report, bonus documents, user manual, test report, NFR evidence, screenshots, UML diagrams; index in [docs/README.md](docs/README.md) |
| `.github/workflows/ci.yml` | Continuous integration: tests and coverage on SQLite and PostgreSQL, Docker image build and smoke tests |
| `requirements.txt`, `requirements-dev.txt` | Runtime packages; runtime plus test packages |
| `pytest.ini` | Test settings (source path, test folder) |

## Technology stack

| Layer | Technology |
|---|---|
| Backend | Python 3.11 or newer, Flask 3.1, Flask-SQLAlchemy 3.1 (SQLAlchemy 2.0), Flask-Login 0.6, Flask-WTF 1.2 (CSRF protection) |
| Frontend | Server-rendered Jinja2 templates, hand-written CSS with light and dark themes, plain JavaScript |
| Database | SQLite for development and tests, PostgreSQL 16 in production (psycopg 3) |
| Servers | Waitress (`src/serve.py`), Gunicorn in the Docker image |
| Tests | pytest 8, pytest-cov 6, Flask test client, Playwright for the browser tests |
| Delivery | Docker, Docker Compose, GitHub Actions, Render blueprint |

## Setup and running

### Prerequisites

- Python 3.11 or newer (`python --version`); CI and the Docker image use Python 3.12
- Git
- For the Docker route only: Docker with Docker Compose

### 1. Get the code

```bash
git clone https://github.com/moatasem-aboubakr/lanes.git
cd lanes
```

### 2. Create a virtual environment and install the packages

Windows (PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
```

macOS and Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

The scripts `deployment\setup_windows.ps1` and `deployment/setup_unix.sh` do the same and also copy
`deployment/.env.example` to `.env`. Run them from the repository root.

### 3. Run the application

```bash
cd src
python serve.py
```

Open <http://localhost:5000>; stop the server with `Ctrl+C`. `python serve.py --port 8080` uses another port.
For development with automatic reloading, run `flask --app wsgi run --debug` inside `src/` instead.

The SQLite database is created at `src/instance/lanes.db` on the first start.

### 4. First use

1. Open the site and choose **Create an account**. The first account of an installation becomes the system
   administrator.
2. On Home choose **New project**. The board starts with the stages To Do, In Progress (WIP limit 5) and Done.
3. Teammates create their own accounts; add them under **Settings › Members** by e-mail and choose a role.
4. Add tasks with **+ Add task**, open a card to edit it, and drag cards between stages.

### Sample data

To try Lanes with content, load the sample data into the empty database before anyone registers (inside `src/`):

```bash
flask --app wsgi load-sample-data
```

It creates four accounts (one per role), the projects *Website Relaunch* and *Mobile App MVP* and 21 tasks, and
prints the e-mail addresses and the shared password. It refuses a database that already has users. The accounts
and the file format are described in [deployment/database/README.md](deployment/database/README.md). To start
over, `flask --app wsgi reset-db` deletes all data after asking for confirmation (`--yes` skips the question).

### Configuration

The application reads its settings from environment variables or from a `.env` file in the repository root or in
`src/`. Copy [deployment/.env.example](deployment/.env.example) to `.env` and adjust it. The main settings are
`APP_ENV` (`development`, `production` or `testing`), `SECRET_KEY` (required in production) and `DATABASE_URL`
(PostgreSQL; empty means the SQLite file). All variables are listed in
[deployment/DEPLOYMENT.md](deployment/DEPLOYMENT.md#configuration-environment-variables).

### Docker (with PostgreSQL)

Production refuses a missing or published secret key, so generate one first.

macOS and Linux:

```bash
export SECRET_KEY="$(python3 -c "import secrets; print(secrets.token_hex(32))")"
docker compose -f deployment/docker-compose.yml up --build --wait
docker compose -f deployment/docker-compose.yml exec web flask --app wsgi load-sample-data   # optional
```

Windows (PowerShell):

```powershell
$env:SECRET_KEY = python -c "import secrets; print(secrets.token_hex(32))"
docker compose -f deployment/docker-compose.yml up --build --wait
```

Open <http://localhost:8000>. `docker compose -f deployment/docker-compose.yml down` stops the stack (`down -v` also
deletes the database). Running the image alone with SQLite, and deploying to Render, are described in
[deployment/DEPLOYMENT.md](deployment/DEPLOYMENT.md).

## Running the tests

From the repository root, with the virtual environment active:

```bash
python -m pytest
python -m pytest --cov=src --cov-report=term-missing --cov-fail-under=85
python -m coverage report --include="src/controllers/*,src/repositories/*" --fail-under=80
```

The second and third commands are the coverage gates of the CI workflow. The suite has 637 tests in 21 modules. On
5 December 2026 all 637 passed, with 96.68 % line coverage of `src/` and 95.85 % for the controllers and
repositories (details in the [test report](docs/Final/TEST_REPORT.md)).

`tests/test_browser.py` (19 tests) drives Microsoft Edge, Google Chrome or Playwright's Chromium. Without Playwright
or a browser these tests are skipped; `python -m playwright install chromium` downloads a browser. CI sets
`LANES_REQUIRE_BROWSER=1`, so there a missing browser fails the run instead.

The tests use an in-memory SQLite database. To run them on PostgreSQL as CI does, point `TEST_DATABASE_URL` at an
empty database that the tests may wipe, for example
`TEST_DATABASE_URL=postgresql://lanes:lanes@localhost:5432/lanes_test python -m pytest`.

## Documentation

| Deliverable | Documents |
|---|---|
| Phase 2: Requirements | [Software Requirements Specification v1.0](docs/SRS/CSAI203_SRS_202400993.pdf) |
| Phase 3: Design | [Design Document v1.0](docs/Design/CSAI203_Design_202400993.pdf) · [Front-end design specification](docs/Design/DESIGN_BRIEF.md) |
| Phase 5: Final delivery | [Final Project Report](docs/Final/CSAI203_FinalReport_202400993.pdf) · [User manual and FAQ](docs/Final/USER_MANUAL.md) · [Test report](docs/Final/TEST_REPORT.md) · [NFR verification results](docs/Final/evidence/nfr-results.md) · [Screenshots](docs/Final/evidence/README.md#screenshots) |
| Bonus | [SRS v2.0](docs/Bonus/CSAI203_SRS_v2_202400993.pdf) · [Design Document v2.0](docs/Bonus/CSAI203_Design_v2_202400993.pdf) · [Bonus Report](docs/Bonus/CSAI203_BonusReport_202400993.pdf) |
| Testing | [Manual test report](tests/manual/MANUAL_TEST_REPORT.md) · [Latest automated test run](tests/reports/pytest_report.txt) |
| Deployment | [Deployment guide](deployment/DEPLOYMENT.md) · [Database schema and sample data](deployment/database/README.md) |
| UML diagrams | [SRS figures](docs/SRS/figures/) · [Design figures](docs/Design/figures/) (SVG; `v2_` marks the version 2.0 diagrams) |
