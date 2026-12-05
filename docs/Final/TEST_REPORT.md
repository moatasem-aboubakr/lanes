# Test Report: Lanes

**Scope:** the 27 functional requirements (FR-01 to FR-27, SRS v2.0) and the six non-functional requirements
(NFR-01 to NFR-06).
**Date of the runs:** 5 December 2026, on the final application code.
**Raw output:** [`tests/reports/pytest_report.txt`](../../tests/reports/pytest_report.txt) (full suite with coverage);
NFR measurements in [`evidence/nfr-results.md`](evidence/nfr-results.md); manual checks in
[`tests/manual/MANUAL_TEST_REPORT.md`](../../tests/manual/MANUAL_TEST_REPORT.md).

## 1. How we test

| Level | Tool | What it checks |
|---|---|---|
| Unit | pytest | Service functions and their rules called directly (validation, permissions, WIP limits, ordering, mentions, sort strategies, password hasher, configuration) |
| Integration over HTTP | Flask test client (`app.test_client()`) | Every route with real forms, redirects, cookies, CSRF tokens, JSON answers and status codes |
| Architecture | pytest on the source tree | The layering rules of NFR-05: controllers call only services, only repositories reach the database, models hold no queries |
| Concurrency | Threads on a database file | Simultaneous requests cannot duplicate a task code, overfill a WIP limit or add a reminder twice |
| Browser | Playwright with Microsoft Edge, Chrome or Chromium | The pages' scripts: keyboard use, focus, drag-and-drop positions and WIP limits, phone layout |
| Deployment | `deployment/smoke_test.py` | A running server end to end over real HTTP (10 checks) |
| Manual | Test script MT-01 to MT-34 | Look and feel, layouts, flows that need a person |

Each test gets a fresh application from `create_app("testing")` and an empty database: SQLite in memory by default,
or the database named by `TEST_DATABASE_URL` (CI uses PostgreSQL 16). Fixtures in `tests/conftest.py` create
users, a project and a team with one member of every role.

## 2. How to reproduce

From the repository root:

```bash
pip install -r requirements-dev.txt
python -m playwright install chromium          # once, only when neither Edge nor Chrome is installed
python -m pytest --cov=src --cov-report=term-missing --cov-fail-under=85
python -m coverage report --include="src/controllers/*,src/repositories/*" --fail-under=80
TEST_DATABASE_URL=postgresql://lanes:lanes@localhost:5432/lanes_test python -m pytest   # an empty database the tests may wipe
```

The CI workflow `.github/workflows/ci.yml` runs the same commands on every push and pull request (Python 3.12,
Ubuntu, Chromium), followed by a Docker build and two smoke tests of the container.

## 3. Results

| Run | Environment | Result | Line coverage |
|---|---|---|---|
| Full suite with the browser tests | Windows 11, Python 3.15.0, SQLite, Microsoft Edge through Playwright 1.65.3 | **637 passed, 0 failed, 0 skipped** (89 s with coverage) | 96.68 % of `src/` |
| CI interpreter | Python 3.12, SQLite, Playwright not installed | 618 passed, 1 skipped (`tests/test_browser.py` as a whole: no Playwright) | 96.63 %; both CI gates passed |
| Production database | Python 3.12, PostgreSQL 16.2 | 617 passed, 2 skipped (`tests/test_browser.py`; the test of SQLite's foreign-key switch, which PostgreSQL does not have) | |
| Smoke test, SQLite | `src/serve.py` (Waitress) with `APP_ENV=production` | 10 of 10 checks passed | |
| Smoke test, PostgreSQL | The same server on PostgreSQL 16.2, after `flask --app wsgi load-sample-data` | 10 of 10 checks passed | |

Coverage by layer, from the first run:

| Part of `src/` | Statements | Missed | Coverage | Target |
|---|---:|---:|---:|---|
| Controllers (`controllers/`) | 535 | 31 | 94.2 % | |
| Repositories (`repositories/`) | 381 | 7 | 98.2 % | |
| Controllers and repositories | 916 | 38 | **95.9 %** | ≥ 80 % (CI gate, bonus 3) |
| Services (`services/`) | 1230 | 13 | **98.9 %** | ≥ 85 % (NFR-05) |
| Models (`models/`) | 272 | 6 | 97.8 % | |
| Whole application | 2772 | 92 | **96.7 %** | ≥ 85 % (CI gate) |

The lines that stay uncovered are mostly the two server entry points `serve.py` and `wsgi.py`, which start a server
and are exercised by the smoke tests instead, and code that runs only on PostgreSQL (the shortening of PostgreSQL
error messages and its index lookup in `repositories/base.py`): in the PostgreSQL run the repositories reach
99.7 %.

## 4. Test modules

| Module | Tests | What it covers |
|---|---:|---|
| `test_auth.py` | 35 | FR-01 registration rules, FR-02 sign-in and sign-out, lockout (also under concurrency), deactivated accounts, safe redirects after sign-in, FR-03 profile and password, NFR-02 password hashing |
| `test_sessions.py` | 20 | FR-02, FR-03, FR-22: signing out, changing the password and deactivation end every session, copied cookies included; no sign-in lasts longer than 14 days |
| `test_projects.py` | 32 | FR-04 projects and keys, archived projects read-only, FR-05 membership rules, FR-06 permission matrix per role, outsiders get 404 |
| `test_board.py` | 21 | FR-07 stages, FR-08 WIP limits and meters, FR-12 moves and ordering, the JSON move API, FR-09 labels |
| `test_tasks.py` | 63 | FR-10 and FR-11 task create, edit, archive and delete, task versions against stale forms, FR-13 assignment, FR-14 due states, FR-15 checklists, FR-16 comments and mentions in any script, FR-18 filters and search, FR-19 My Tasks |
| `test_task_flows.py` | 14 | The task panel's forms over HTTP: filters kept after every action, the full "New task" form, reordering with the keyboard, refused saves that keep what was typed |
| `test_activity.py` | 23 | FR-17 activity log and filters, FR-20 notifications and due-date reminders, FR-21 statistics and CSV export, FR-22 administration |
| `test_v2_features.py` | 38 | SRS v2.0: FR-23 estimates, FR-24 duplication, FR-25 editing own comments, FR-26 notification preferences, FR-27 board sorting (the Strategy classes) |
| `test_integrity.py` | 22 | NFR-04 under concurrent requests: task codes, positions, WIP limits, stage rules, stale forms, changes refused once a project is archived |
| `test_input.py` | 54 | NFR-04 at the input boundary: ids and numbers read strictly, the move API's JSON, text limits and line breaks |
| `test_security.py` | 45 | NFR-02 at the HTTP boundary: same-site redirects, security headers and the CSP nonce, JSON 401 for the API, 413 answers, NUL characters refused |
| `test_ui_permissions.py` | 20 | FR-04 and FR-06: the pages offer exactly the controls the server accepts, for every role |
| `test_views.py` | 20 | Every page renders, friendly error pages, CSRF and cookie flags, escaping, health check, stale task links |
| `test_accessibility.py` | 54 | NFR-03 in the markup and the style sheet: contrast in both themes, focus indicators, headings, skip link, word wrapping |
| `test_browser.py` | 19 | NFR-03 in a real browser: keyboard paths, focus, phone navigation, unsaved panel input, drag-and-drop positions, WIP limits and story points |
| `test_performance.py` | 4 | NFR-01 response times with 200 tasks; the number of SQL statements does not grow with the project |
| `test_architecture.py` | 75 | Bonus 1C and NFR-05: the layering rules, checked on the syntax tree of every module |
| `test_repositories.py` | 26 | Bonus 1C: unit of work, health check, LIKE escaping, task search, foreign keys, concurrent writes, schema upgrades |
| `test_config.py` | 31 | Bonus 1B, NFR-02, NFR-06: configurations chosen by `APP_ENV`, settings read from the environment, production secret-key policy |
| `test_factory.py` | 10 | Bonus 1B and 1D: each app has its own event bus and password hasher (Adapter), the CLI commands, Gunicorn's start-up hook |
| `test_database_files.py` | 11 | The committed SQL schemas match the models; the sample data loads through the services, only into an empty database |
| **Total** | **637** | |

The module docstrings name the requirements each module verifies. The full mapping of every requirement to its
implementation and tests is the traceability matrix of the
[Design Document v2.0](../Bonus/CSAI203_Design_v2_202400993.pdf).

## 5. Verification of the non-functional requirements

Details, methods and raw numbers: [`evidence/nfr-results.md`](evidence/nfr-results.md).

| NFR | Success criterion (SRS 3.4) | Evidence | Result |
|---|---|---|---|
| NFR-01 Performance | Every page < 2 s; move < 0.5 s (200 tasks, 4 members, 20 comments) | `evidence/measure_nfr.py` over HTTP against Waitress: slowest page median 29.5 ms (95th percentile 31.3 ms), move median 12.8 ms (13.4 ms); `test_performance.py` asserts both budgets and constant query counts | Met |
| NFR-02 Security | No plain-text passwords; forbidden actions refused; POST without CSRF token rejected; payloads shown as text | scrypt hashes in the database; lockout after 5 failures; CSRF refused on forms and on the API; 403 and 404 for forbidden access; script payload escaped; external redirect targets ignored; `test_security.py`, `test_auth.py`, `test_sessions.py`, `test_projects.py` | Met |
| NFR-03 Usability | No horizontal page scroll at 360 px; Lighthouse accessibility ≥ 90; 3 of 3 testers finish 5 core tasks | 0 px overflow on 18 pages at 360 px in both themes; axe-core: 0 violations in 72 audits; scripted keyboard path; `test_accessibility.py`, `test_browser.py` | Met for the automated part. The Lighthouse audit (MT-19) and the session with three testers are still to be done by the team |
| NFR-04 Reliability | No unhandled exceptions; documented status and message for each error; contiguous positions | Every error case answered with its status and message, as a page or as JSON; positions 0..n-1 after every series of moves; `test_integrity.py`, `test_input.py`, `test_views.py` | Met |
| NFR-05 Maintainability | All tests pass on every merge; service-layer coverage ≥ 85 % | 637 passed; services 98.9 %; layering checked by `test_architecture.py`; CI runs on every push and pull request | Met |
| NFR-06 Portability | Set-up ≤ 10 minutes; `GET /healthz` returns 200 `{"status": "ok"}` | New environment and runtime install: 77 s; developer install of the README: 4 min 41 s; health check 200; CI builds the Docker image and smoke-tests it alone and with PostgreSQL | Met |

## 6. Manual tests

The manual test script (MT-01 to MT-34) covers what an automated test cannot judge well. On 5 December 2026,
18 of the 34 checks were run in headless Microsoft Edge driven by Playwright, and all of them passed: drag-and-drop
and its WIP refusal, layouts at 360 px, dark mode, keyboard paths, axe-core audits and every SRS v2.0 feature. The
other 16, among them the Lighthouse audit (MT-19), are to be run by the team, together with the usability session
of NFR-03. For each of them the manual report names the automated tests that already check the same behaviour,
where there are any.

## 7. Defects found and fixed

Testing found defects throughout the project. Each was fixed together with a regression test, so it cannot return
unnoticed.

| When | How it was found | Problem | Fix |
|---|---|---|---|
| First test runs | pytest warning | A new task was attached to its project before its assignees and labels were resolved (SQLAlchemy autoflush warning) | Related objects are resolved first, then the task is built (`task_service.create_task`) |
| First test runs | Review | Searching a code such as `WEB-12` ignored the other filters | The code match became a condition inside the same filtered query |
| Deployment | Review | `postgres://` URLs from hosting platforms did not select the psycopg 3 driver | `config.database_url` rewrites them to `postgresql+psycopg://` |
| Deployment | Review | Production could start with the development secret key | Production refuses a missing, short or published `SECRET_KEY` |
| Code review | Test of the permission matrix | An admin could demote another admin | Only the owner may change an admin's role (`project_service.change_role`) |
| Code review | Test with foreign keys | Deleting a task or project left notifications pointing to it on SQLite | SQLite connections enforce foreign keys (`repositories/base.py`), so the notifications are deleted with their task (`ON DELETE CASCADE`) as on PostgreSQL |
| Manual test MT-16 | Browser at 375 px | The Settings page overflowed sideways by 176 px | Grid children may shrink and rows wrap on phones; 0 px overflow on every page |
| Speed check | Timing in the browser | The Flask development server took 100–320 ms per page on Windows | `src/serve.py` serves with Waitress: full board load 109 ms instead of 615 ms |
| Final iteration | Requirement-by-requirement audit of the application against SRS v1.0, then further review rounds | The audit found 71 defects in security, data integrity, input handling, accessibility and usability. Examples from the audit and the later rounds: concurrent requests that gave two tasks the same code; ids such as "²" that crashed a page; production accepting secret keys published in the repository, with which anyone could forge a sign-in cookie; task titles exported to CSV as live spreadsheet formulas; board filters that applied themselves on every arrow-key press | Each defect was fixed with a regression test and checked again. These tests begin their description with "Regression:" |
