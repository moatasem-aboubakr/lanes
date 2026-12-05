# Non-functional requirements: verification results

Measurements and checks of the six non-functional requirements of the SRS (section 3.4), taken on
**5 December 2026** on the final application code. Every number below comes from a run on that day; the method of
each check is given with its result so that it can be repeated.

## Summary

| NFR | Success criterion (SRS 3.4) | Result | Verdict |
|-----|-----------------------------|--------|---------|
| NFR-01 Performance | Every page < 2 s; move request < 0.5 s (200 tasks, 4 members, 20 comments) | Slowest page: median 29.5 ms, 95th percentile 31.3 ms. Move API: median 12.8 ms, 95th percentile 13.4 ms | Met |
| NFR-02 Security | No plain-text passwords; forbidden actions refused; every POST without a valid CSRF token rejected; payloads shown as text | scrypt hashes; lockout after 5 failures; CSRF refused on forms and on the API; 403/404 for forbidden access; script payload escaped; external redirect targets ignored | Met |
| NFR-03 Usability | No horizontal page scroll at 360 px (except the board); Lighthouse accessibility ≥ 90; 3 of 3 testers finish 5 core tasks | 0 px overflow on 18 pages; axe-core: 0 violations in 72 audits; keyboard paths pass. Lighthouse and the tester session were not part of these checks | Met for the automated part |
| NFR-04 Reliability | 0 unhandled exceptions; documented status and message for each error; positions always contiguous | Every error case answered with its status and message (pages and JSON); positions 0..n-1 in every stage after 24 and 56 moves | Met |
| NFR-05 Maintainability | All tests pass; service-layer line coverage ≥ 85 % | 637 passed, 0 failed, 0 skipped; service-layer coverage 99 % | Met |
| NFR-06 Portability | Set-up ≤ 10 minutes; `GET /healthz` returns 200 `{"status": "ok"}` | New environment, runtime install and start: 77 s; developer install of the README: 4 min 41 s; health check 200 `{"status":"ok"}` | Met |

## Test environment

| Item | Value |
|------|-------|
| Computer | Laptop, Intel Core Ultra 9 285HX (24 cores), 64 GB RAM, NVMe SSD |
| Operating system | Windows 11 (10.0.26200) |
| Runtime | Python 3.15.0, Flask 3.1.1, SQLAlchemy 2.0.59, Waitress 3.0.2 (8 threads, `src/serve.py`) |
| Database | SQLite 3.53.4, database file on the SSD |
| Browser checks | Microsoft Edge 158.0.4370.61 (headless) driven by Playwright 1.65.3; axe-core 4.14.1 (axe-playwright-python 0.1.10) |
| Application settings | `APP_ENV=production` with a random 64-character `SECRET_KEY` for the HTTP measurements and checks; `LANES_INSECURE_COOKIES=1` where a client had to sign in over plain HTTP on the same machine. The accessibility audit used `APP_ENV=development`, which serves the same pages |

Client and server ran on the same computer, so the times contain no network latency.

## NFR-01 Performance

**Method.** [`measure_nfr.py`](measure_nfr.py) builds a project with 200 tasks, 4 members (owner, admin and two
members) and 20 comments on one task in a temporary SQLite database, through the service layer. Each task has two
assignees, up to two labels, an estimate on five of six tasks, a due date on four of five, one checklist item and one
comment; the owner is assigned to all 200. The script then:

1. counts the SQL statements of one request to each page with Flask's test client (one application context per
   request, as in production);
2. starts `src/serve.py` (Waitress, production settings) and, signed in as the owner, sends 2 warm-up requests and
   then 20 timed requests to each page, one after the other on a kept-alive HTTP connection. A time runs from sending
   the request until the whole response has been read. The 95th percentile is the nearest-rank value (the 19th of
   the 20 sorted times). The move requests alternate one task between *To Do* and *Done*.

**Result** (run at 17:50 local time, `python docs/Final/evidence/measure_nfr.py`):

| Request | Median (ms) | 95th percentile (ms) | Response size (KB) | SQL statements |
|---|---:|---:|---:|---:|
| Board (200 tasks) | 27.8 | 28.9 | 300.7 | 16 |
| Board with the task panel (20 comments) | 29.5 | 31.3 | 336.1 | 16 |
| Home | 20.3 | 20.9 | 17.1 | 26 |
| My tasks | 13.0 | 13.2 | 103.5 | 10 |
| Search (matches every task, shows 100) | 10.6 | 10.9 | 101.9 | 10 |
| Activity (page 1) | 4.7 | 5.0 | 18.8 | 12 |
| Insights | 11.2 | 11.5 | 14.9 | 14 |
| Move API (`POST /api/tasks/<id>/move`) | 12.8 | 13.4 | 0.6 | 22 |

The slowest page (the board with the task panel open) answers in 1.6 % of the 2 s budget at the 95th percentile, and
the move API in 2.7 % of its 0.5 s budget. The number of SQL statements of a page does not grow with the project:
`tests/test_performance.py` asserts that the board (also with a task open), search, My tasks and Home run as many
statements with 3 tasks and 4 members as with 12 tasks and 6 members, and that a move runs the same number of
statements with 3 or with 9 stages.

## NFR-02 Security

**Response headers of a real page.** `GET /login` from the production settings as deployed behind HTTPS (secure
cookies on), captured with `curl -D -`. The nonce changes with every response and the session value is signed;
both are shown as placeholders:

```text
HTTP/1.1 200 OK
Content-Length: 4569
Content-Security-Policy: default-src 'self'; script-src 'self' 'nonce-<new value per response>'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'self'; object-src 'none'
Content-Type: text/html; charset=utf-8
Cross-Origin-Opener-Policy: same-origin
Date: Sat, 05 Dec 2026 15:34:03 GMT
Permissions-Policy: camera=(), microphone=(), geolocation=()
Referrer-Policy: strict-origin-when-cross-origin
Server: Lanes
Set-Cookie: session=<signed value>; Secure; HttpOnly; Path=/; SameSite=Lax
Strict-Transport-Security: max-age=31536000; includeSubDomains
Vary: Cookie
X-Content-Type-Options: nosniff
X-Frame-Options: DENY
```

`Strict-Transport-Security` and the `Secure` cookie flag are sent only when cookies are secure (HTTPS); with
`LANES_INSECURE_COOKIES=1` for local HTTP both are left out and every other header stays.

**Password storage.** The `password_hash` column of all six demo accounts starts with `scrypt:32768:8:1$`
(scrypt with N = 32768, r = 8, p = 1, followed by a per-password salt and the hash); no column holds a password.

The following checks ran over HTTP against Waitress with production settings, on a copy of the demo database used for
the screenshots (Laila: project owner and system administrator; Sara: viewer in *Website Relaunch*; Youssef: not a
member of *Mobile App MVP*; Karim: deactivated account).

**Lockout.** A new account was registered over HTTP, then a new browser session tried to sign in:

| Attempt | Password | Status | Message shown |
|---------|----------|-------:|---------------|
| 1 to 5 | wrong | 401 | Incorrect email or password. |
| 6 | correct | 401 | Too many failed attempts. Try again in 5 minute(s). |
| 7, from another browser | correct | 401 | Too many failed attempts. Try again in 5 minute(s). |
| Unknown e-mail address | any | 401 | Incorrect email or password. (the same message, so accounts cannot be discovered) |

**CSRF protection** (signed in as the owner):

| Request | Status | Answer |
|---------|-------:|--------|
| `POST /projects/new` without `csrf_token` | 302 to `/home` | Toast "Your session expired. Please try again."; no project was created |
| `POST /api/tasks/<id>/move` without the `X-CSRFToken` header | 400 | `{"error":"Your session expired. Reload the page."}` |
| The same request with a forged `X-CSRFToken` | 400 | `{"error":"Your session expired. Reload the page."}` |
| The same request with the page's token (control) | 200 | The task was moved |

**Access control, escaping and redirects:**

| Request | Status | Answer |
|---------|-------:|--------|
| Viewer moves a task through the API | 403 | `{"error":"You do not have permission to do that."}` |
| Non-administrator opens `/admin` | 403 | Error page "You don't have access" / "Administrators only." |
| Non-member opens another project's board | 404 | Error page "Not found" / "Project not found." |
| Non-member reads one of that project's tasks through the API | 404 | `{"error":"Task not found."}` (the same as for a task that does not exist) |
| Deactivated account signs in | 401 | "This account has been deactivated. Contact an administrator." |
| Comment `<script>alert("x")</script><img src=x onerror=alert(1)>` | 302 | Saved; the task panel shows it as text (`&lt;script&gt;…`), no script element |
| Sign in with `next=https://evil.example/`, `next=//evil.example/` or `next=/\evil.example` | 302 | `Location: /home` in all three cases |
| Sign in with `next=/projects/1` (same site) | 302 | `Location: /projects/1` |

**Security test files** (automated, part of the 637 tests of NFR-05):

| File | Tests | Covers |
|------|------:|--------|
| `tests/test_security.py` | 45 | Redirects that stay on the site, security headers and a fresh CSP nonce per response, HSTS only with secure cookies, task ids that non-members cannot probe, JSON 401 for the API, 413 answers, NUL characters refused |
| `tests/test_auth.py` | 35 | Registration rules, sign-in and sign-out, lockout (also under concurrency), deactivated accounts, safe redirects after sign-in, password hashing |
| `tests/test_sessions.py` | 20 | Sign-out, password change and deactivation end every session, copied cookies included; no sign-in lasts longer than 14 days |
| `tests/test_projects.py` | 32 | Permission matrix per role, membership rules, archived projects read-only |
| `tests/test_ui_permissions.py` | 20 | Pages offer only the controls the server accepts |
| `tests/test_views.py` | 20 | CSRF enforced when enabled, cookie flags, escaping of user input, production refuses the default secret key |
| `tests/test_config.py` | 31 | Configuration from the environment; production refuses short or published secret keys |

## NFR-03 Usability

**axe-core audit.** Each main page was opened in Edge, signed in as the owner where the page needs it, and audited
with axe-core 4.14.1 (all rules it enables by default: WCAG 2.x level A and AA rules and best practices) at 360×740
and at 1280×800, in the light and in the dark theme: 18 pages × 4 = 72 audits. Cells give the violations by impact as
critical / serious / moderate / minor.

| Page | Path | 360×740 light | 360×740 dark | 1280×800 light | 1280×800 dark |
|------|------|:---:|:---:|:---:|:---:|
| Landing | `/` | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 |
| Sign in | `/login` | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 |
| Create account | `/register` | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 |
| Home | `/home` | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 |
| Board | `/projects/1` | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 |
| Board, task panel open | `/projects/1?task=24` | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 |
| Board sorted by priority | `/projects/1?sort=priority` | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 |
| New task | `/projects/1/tasks/new` | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 |
| New project | `/projects/new` | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 |
| Project settings | `/projects/1/settings` | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 |
| Activity | `/projects/1/activity` | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 |
| Insights | `/projects/1/insights` | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 |
| My tasks | `/my-tasks` | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 |
| Search | `/search?q=access` | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 |
| Inbox | `/notifications` | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 |
| Profile | `/profile` | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 |
| Administration | `/admin` | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 |
| Error page | `/no-such-page` (404) | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 | 0/0/0/0 |

Each audit passed between 28 and 42 rules. axe-core also lists checks it cannot decide automatically ("needs
review"); these are not violations:

- `color-contrast` on 9 pages, where axe-core cannot compute the background colour: text in the select boxes (their
  arrow is a background image), the labels and short numbers of the Insights charts (gradient backgrounds), and text
  that is partly covered in areas that scroll sideways (the Administration table and the project tabs at 360 px, the
  board's "Add stage" link at 1280 px). `tests/test_accessibility.py` checks the contrast of the colour tokens of
  both themes against WCAG AA.
- `aria-prohibited-attr` on Home: the summary strip is a `div` with `aria-label="Your work at a glance"` but no role,
  and axe-core reports that "aria-label attribute is not well supported on div elements with no valid role attribute".

**Horizontal overflow at 360 px.** On each of the 18 pages, in both themes, `document.documentElement.scrollWidth`
minus `clientWidth` was **0 px** at 360×740 (and also at 1280×800): no page scrolls sideways. The board's columns
scroll inside their own region, which the SRS allows.

**Keyboard path.** Scripted in Edge with key presses only; the focus indicator is the computed style of the focused
element.

| Step | Key | Expected and observed | Focus indicator |
|-----:|-----|------------------------|-----------------|
| 1 | Tab (board loaded, 1280×800) | "Skip to content" link has the focus | 2 px solid outline, accent colour |
| 2 | Enter | Focus moves to the main content | (container, not a control) |
| 3 | / | The board's filter text box has the focus | 3 px focus ring |
| 4 | Tab × 9 | Through the filters, Sort, Apply and the scrollable board to the first card | 2 px solid outline |
| 5 | Enter | The task panel opens and the dialog has the focus | (dialog) |
| 6 | Tab × 12 | The focus stays inside the dialog at every step; the page behind it is inert | 2 px solid outline on the last control reached |
| 7 | Esc | The panel closes and the focus is back on the card that opened it | 2 px solid outline |
| 8 | Tab, Tab (Home, 360×740) | Skip link, then the menu button | 2 px solid outline |
| 9 | Enter | The navigation opens and its first link has the focus | 2 px solid outline |
| 10 | Esc | The navigation closes and the menu button has the focus again | 2 px solid outline |

All ten steps behaved as expected.

**Observations.** On a 390 px phone the task panel's title field shows one line, so a long title is cut at the
field's edge (see `../screenshots/task-panel-mobile.png`); the whole title is kept and scrolls inside the field.
Lighthouse was not run (Node.js is not installed on the measuring computer; Lighthouse's accessibility category uses
the same axe-core rules). The task-based session with three testers is a manual check and is not part of these
results.

## NFR-04 Reliability

Over HTTP against Waitress with production settings, signed in as the project owner unless noted:

**Friendly error pages**

| Request | Status | Page shown |
|---------|-------:|------------|
| `GET /no-such-page` | 404 | "Not found" / "This page does not exist or was moved." |
| `GET /projects/999999` | 404 | "Not found" / "Project not found." |
| `GET /logout` (a POST-only action) | 405 | "Request failed" / "That action is not allowed here." |
| `GET /search?q=%00` (NUL character) | 400 | "Request failed" / "The request contains a NUL character (U+0000), which is not allowed." |
| `POST /projects/new` with a 1.1 MB body (limit 1 MB) | 302 back to the form | Toast "The data you sent is too large. Nothing was saved." |
| `GET /admin` as a non-administrator | 403 | "You don't have access" / "Administrators only." |
| A route that raises an exception (added to a separate instance of the app for this check) | 500 | "Something went wrong" / "Something went wrong on our side. Nothing was saved." |

Every error page offers a "Back to Lanes" link, and signed-in users keep the navigation.

**JSON API errors**

| Request | Status | Body |
|---------|-------:|------|
| `GET /api/tasks/<id>` while signed out | 401 | `{"error":"Sign in required."}` |
| `GET /api/tasks/999999` | 404 | `{"error":"Task not found."}` |
| `GET /api/tasks/<id>/move` | 405 | `{"error":"That action is not allowed here."}` |
| Move with `{}` | 400 | `{"error":"stage_id and position are required."}` |
| Move with the body `{` (invalid JSON) | 400 | `{"error":"stage_id and position are required."}` |
| Move with `stage_id` as text | 400 | `{"error":"stage_id and position must be integers."}` |
| Move to a stage of another project | 404 | `{"error":"Stage not found."}` |
| Move into *Review* at its WIP limit (3/3) | 400 | `{"error":"“Review” has reached its WIP limit of 3. Finish or move a task first, or raise the limit."}` |
| Move with a 1.1 MB body | 413 | `{"error":"The data you sent is too large. Nothing was saved."}` |
| A route under `/api/` that raises an exception (separate instance, as above) | 500 | `{"error":"Something went wrong on our side. Nothing was saved."}` |

The log of the Waitress server during these checks holds no traceback: only its start-up line and three information
lines for the refused CSRF tokens.

**Board order.** After the 24 moves of the NFR-01 run, the cards of every stage held the positions 0..n-1. The demo
database of the screenshots (39 tasks in 10 stages, after 56 moves between stages through the service layer) also
has contiguous positions in every stage and no task code given twice.
`tests/test_integrity.py` (22 tests) and `tests/test_input.py` (54 tests) check the same under concurrent requests
and malformed input.

## NFR-05 Maintainability

**Method.** `python -m pytest --cov=src/services --cov-report=term` from the repository root (with `-q` from
`pytest.ini`); the browser tests ran in Edge.

**Result:** 637 tests collected, **637 passed, 0 failed, 0 skipped**, in 82 s including the coverage measurement.

| Module | Statements | Missed | Coverage |
|--------|-----------:|-------:|---------:|
| `activity_service.py` | 84 | 0 | 100 % |
| `admin_service.py` | 35 | 0 | 100 % |
| `analytics_service.py` | 59 | 0 | 100 % |
| `auth_service.py` | 117 | 2 | 98 % |
| `board_sorting.py` | 38 | 0 | 100 % |
| `errors.py` | 17 | 0 | 100 % |
| `events.py` | 22 | 0 | 100 % |
| `formatting.py` | 5 | 0 | 100 % |
| `mentions.py` | 46 | 0 | 100 % |
| `parsing.py` | 18 | 0 | 100 % |
| `password_hasher.py` | 22 | 0 | 100 % |
| `permissions.py` | 42 | 1 | 98 % |
| `project_service.py` | 137 | 3 | 98 % |
| `sample_data_service.py` | 61 | 0 | 100 % |
| `stage_service.py` | 153 | 5 | 97 % |
| `system_service.py` | 3 | 0 | 100 % |
| `task_service.py` | 371 | 2 | 99 % |
| `__init__.py` | 0 | 0 | 100 % |
| **Service layer (`src/services`)** | **1230** | **13** | **99 %** |

The layering rules of NFR-05 (controllers without business rules, models without HTTP code, templates without
queries) are checked on the source tree by `tests/test_architecture.py` (75 tests), which passed in the same run.

## NFR-06 Portability

**Health check.** `GET /healthz` on Waitress with production settings:

```text
HTTP/1.1 200 OK
Content-Length: 16
Content-Type: application/json
Date: Sat, 05 Dec 2026 15:34:03 GMT

{"status":"ok"}
```

The response carries the same security headers as the page above (omitted here).

**Fresh installation.** Each variant measured once in a new virtual environment (Python 3.15.0), with every package
downloaded from PyPI (pip cache off):

| Step | Command | Time |
|------|---------|-----:|
| Create the virtual environment | `python -m venv <folder>` | 2.0 s |
| Install the runtime requirements | `pip install --no-cache-dir -r requirements.txt` (16 packages, 3.3 MB of wheels) | 74.0 s |
| Start the application | `python src/serve.py` on a new SQLite database, until `GET /healthz` returned 200 `{"status": "ok"}` | 1.1 s |
| **Total, runtime set-up** | | **77.1 s** |
| Developer set-up of the README: a new virtual environment, then `pip install --no-cache-dir -r requirements-dev.txt` | 25 packages, 48.0 MB of wheels (42.6 MB of them Playwright) | **281.0 s** |

Both stay well under the 10 minutes of the criterion; the time depends mostly on the download speed of the
connection. The browser download of `python -m playwright install chromium`, needed for the browser tests only when
neither Edge nor Chrome is installed, was not timed. The Docker and PostgreSQL route (`deployment/docker-compose.yml`)
was not timed on this computer, where Docker is not installed; the CI workflow builds the image and runs
`deployment/smoke_test.py` against it alone and with PostgreSQL.

## Repeating the measurements

| Check | How |
|-------|-----|
| NFR-01 times and SQL statements, NFR-04 board order | `python docs/Final/evidence/measure_nfr.py` (about 10 s; prints the table above) |
| NFR-02 headers, NFR-06 health check | Start the app with `APP_ENV=production` and a `SECRET_KEY` of at least 32 characters (`python src/serve.py`), then `curl -i http://localhost:5000/login` and `curl -i http://localhost:5000/healthz` |
| NFR-02 and NFR-04 requests | The same server with `LANES_INSECURE_COOKIES=1`; sign in, then send the requests of the tables above (for the API, the `X-CSRFToken` header carries the token of the page's `csrf-token` meta tag) |
| NFR-03 audit | Playwright with Edge or Chromium and `axe-playwright-python` (not in `requirements-dev.txt`): open each page at 360×740 and 1280×800 with `localStorage["lanes-theme"]` set to `light` or `dark`, run axe-core, read `scrollWidth - clientWidth` of the document |
| NFR-05 | `python -m pytest --cov=src/services --cov-report=term` |
