"""NFR-01 and NFR-04 evidence: response times, SQL statements per request and board order on a realistic project.

Builds a project with 200 tasks, 4 members and 20 comments on one task in a temporary SQLite database, through
the service layer (so every rule applies), then:

1. counts the SQL statements of one request to each page in-process (Flask test client, one app context per
   request, as in production);
2. serves the database with Waitress (src/serve.py, production settings) and times each page and the move API
   over real HTTP: 2 warm-up requests, then --requests timed ones, one after the other on a kept-alive
   connection, from sending the request until the whole response is read;
3. checks that the cards of every stage still hold the positions 0..n-1 after all the moves (NFR-04).

It prints a Markdown table with the median and the 95th percentile (nearest rank) of each request. Run it from
the repository root once the requirements are installed; the temporary database is deleted afterwards:

    python docs/Final/evidence/measure_nfr.py [--requests 20] [--port 5099]
"""
import argparse
import http.client
import json
import math
import os
import platform
import re
import secrets
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from datetime import date, timedelta
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src"
PASSWORD = "Measure-2026"
TASKS, COMMENTS_ON_ONE_TASK = 200, 20
CSRF_META = re.compile(r'<meta name="csrf-token" content="([^"]+)"')
TITLES = ["Update the onboarding guide", "Fix the login redirect", "Design the settings page",
          "Review the API errors", "Write the release notes", "Test the phone layout", "Migrate the old reports",
          "Refactor the CSV export"]


def build_dataset():
    """The measured project, created through the services; returns the app and the ids the requests use."""
    sys.path.insert(0, str(SRC))
    import repositories
    from app import create_app
    from models import Role
    from services import auth_service, project_service, task_service

    app = create_app()
    with app.app_context():
        repositories.create_schema()
        users = [auth_service.register(name, f"{name.split()[0].lower()}@example.com", PASSWORD)
                 for name in ("Olivia Owner", "Adam Admin", "Mia Member", "Max Member")]
        owner = users[0]
        project = project_service.create_project(owner, "Performance check", key="PERF")
        for user, role in zip(users[1:], (Role.ADMIN, Role.MEMBER, Role.MEMBER)):
            project_service.add_member(owner, project, user.email, role)
        todo, doing, done = sorted(project.stages, key=lambda s: s.position)
        labels = [label.id for label in project.labels]
        tasks = []
        for i in range(TASKS):
            stage = doing if i < 5 else (todo if i % 2 else done)  # "In Progress" holds its WIP limit of 5
            teammate = users[1 + i % 3]
            due = None if i % 5 == 4 else (date.today() + timedelta(days=i % 14 - 3)).isoformat()
            task = task_service.create_task(
                owner, project, f"{TITLES[i % len(TITLES)]} ({i + 1})", stage.id,
                "Acceptance criteria and links for this task.", ["low", "medium", "high", "urgent"][i % 4], due,
                [owner.id, teammate.id], labels[:i % 3], [1, 2, 3, 5, 8, None][i % 6])
            task_service.add_subtask(owner, task, "Check the result")
            task_service.add_comment(teammate, task, "Progress update: on track.")
            tasks.append(task)
        busy = tasks[0]  # the task opened in the panel gets 20 comments in all
        for n in range(COMMENTS_ON_ONE_TASK - 1):
            task_service.add_comment(users[n % 4], busy, f"Update {n + 2} on this task.")
        moved = next(t for t in tasks if t.stage_id == todo.id)
        ids = {"project": project.id, "busy": busy.id, "moved": moved.id, "todo": todo.id, "done": done.id,
               "email": owner.email}
    return app, ids


def board_positions(database):
    """NFR-04: (moves logged, stages whose cards do not hold the positions 0..n-1) after the run's moves."""
    with closing(sqlite3.connect(database)) as connection:
        moves = connection.execute("SELECT count(*) FROM activity_logs WHERE action = 'task.moved'").fetchone()[0]
        columns = {}
        for stage_id, position in connection.execute("SELECT stage_id, position FROM tasks ORDER BY position"):
            columns.setdefault(stage_id, []).append(position)
    return moves, [stage for stage, positions in columns.items() if positions != list(range(len(positions)))]


def requests_to_measure(ids):
    """(name, method, path, body maker) for every request; the move alternates between two stages."""
    board = f"/projects/{ids['project']}"

    def move(n):
        return json.dumps({"stage_id": ids["done"] if n % 2 == 0 else ids["todo"], "position": 0})

    return [("Board (200 tasks)", "GET", board, None),
            ("Board with the task panel (20 comments)", "GET", f"{board}?task={ids['busy']}", None),
            ("Home", "GET", "/home", None),
            ("My tasks", "GET", "/my-tasks", None),
            ("Search (matches every task, shows 100)", "GET", "/search?q=task", None),
            ("Activity (page 1)", "GET", f"{board}/activity", None),
            ("Insights", "GET", f"{board}/insights", None),
            ("Move API (POST /api/tasks/<id>/move)", "POST", f"/api/tasks/{ids['moved']}/move", move)]


def count_statements(app, ids):
    """SQL statements of one request to each page, counted in-process on the same database."""
    from sqlalchemy import event

    from extensions import db

    client = app.test_client()
    statements = []
    with app.app_context():
        event.listen(db.engine, "before_cursor_execute", lambda *args: statements.append(args[2]))

    def run(method, path, **kwargs):
        with app.app_context():
            statements.clear()
            # Plain HTTP like the timed requests: over HTTPS, CSRF protection also requires a Referer header.
            response = client.open(path, method=method, base_url="http://localhost", **kwargs)
            return response, len(statements)

    page, _ = run("GET", "/login")
    token = CSRF_META.search(page.get_data(as_text=True)).group(1)
    run("POST", "/login", data={"email": ids["email"], "password": PASSWORD, "csrf_token": token})
    run("GET", "/home")  # the first visit to Home creates the due-date reminders
    api_headers = {"Content-Type": "application/json", "X-CSRFToken": token}
    counts = {}
    for name, method, path, body in requests_to_measure(ids):
        extra = {"data": body(0), "headers": api_headers} if body else {}
        response, counts[name] = run(method, path, **extra)
        assert response.status_code == 200, (path, response.status_code)
        if body:
            run(method, path, data=body(1), headers=api_headers)  # move it back
    return counts


class Browser:
    """A kept-alive HTTP connection with a cookie jar."""

    def __init__(self, port):
        self.connection = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        self.cookies = {}

    def send(self, method, path, body=None, headers=None):
        headers = dict(headers or {})
        if self.cookies:
            headers["Cookie"] = "; ".join(f"{key}={value}" for key, value in self.cookies.items())
        start = time.perf_counter()
        self.connection.request(method, path, body=body, headers=headers)
        response = self.connection.getresponse()
        data = response.read()
        elapsed = time.perf_counter() - start
        for header in response.headers.get_all("Set-Cookie") or []:
            self.cookies.update({key: morsel.value for key, morsel in SimpleCookie(header).items()})
        return response.status, data, elapsed


def wait_until_healthy(server, port, timeout=60):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and server.poll() is None:
        try:
            status, _, _ = Browser(port).send("GET", "/healthz")
            if status == 200:
                return
        except OSError:
            pass
        time.sleep(0.25)
    raise RuntimeError(f"the server on port {port} did not answer /healthz (is the port free?)")


def time_requests(port, ids, count):
    browser = Browser(port)
    _, page, _ = browser.send("GET", "/login")
    token = CSRF_META.search(page.decode()).group(1)
    form = urlencode({"email": ids["email"], "password": PASSWORD, "csrf_token": token})
    status, _, _ = browser.send("POST", "/login", form, {"Content-Type": "application/x-www-form-urlencoded"})
    assert status == 302, f"sign-in answered {status}"
    results = {}
    for name, method, path, body in requests_to_measure(ids):
        headers = {"Content-Type": "application/json", "X-CSRFToken": token} if body else {}
        times, size = [], 0
        for n in range(count + 2):
            status, data, elapsed = browser.send(method, path, body(n) if body else None, headers)
            assert status == 200, (path, status, data[:200])
            if n >= 2:  # the first two requests warm up the server
                times.append(elapsed * 1000)
                size = len(data)
        ordered = sorted(times)
        results[name] = (statistics.median(ordered), ordered[math.ceil(0.95 * len(ordered)) - 1], size)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--requests", type=int, default=20, help="timed requests per page (default 20)")
    parser.add_argument("--port", type=int, default=5099, help="port for the Waitress server (default 5099)")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        os.environ.update({"APP_ENV": "production", "SECRET_KEY": secrets.token_hex(32),
                           "LANES_INSECURE_COOKIES": "1",  # plain HTTP on this machine
                           "DATABASE_URL": f"sqlite:///{Path(folder, 'nfr.db').as_posix()}"})
        started = time.perf_counter()
        app, ids = build_dataset()
        print(f"Dataset: {TASKS} tasks, 4 members, {COMMENTS_ON_ONE_TASK} comments on one task "
              f"(built in {time.perf_counter() - started:.1f} s)", file=sys.stderr)
        statements = count_statements(app, ids)
        server = subprocess.Popen([sys.executable, str(SRC / "serve.py"), "--host", "127.0.0.1",
                                   "--port", str(args.port)], cwd=ROOT,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            wait_until_healthy(server, args.port)
            timings = time_requests(args.port, ids, args.requests)
        finally:
            server.terminate()
            server.wait()
            with app.app_context():
                from extensions import db
                db.engine.dispose()
        moves, broken = board_positions(Path(folder, "nfr.db"))
    print(f"Python {platform.python_version()}, SQLite {sqlite3.sqlite_version}, {platform.platform()}, "
          f"{date.today().isoformat()}; {args.requests} timed requests each\n")
    print("| Request | Median (ms) | 95th percentile (ms) | Response size (KB) | SQL statements |")
    print("|---|---:|---:|---:|---:|")
    for name, (median, p95, size) in timings.items():
        print(f"| {name} | {median:.1f} | {p95:.1f} | {size / 1024:.1f} | {statements[name]} |")
    print(f"\nBoard positions after {moves} moves: "
          f"{'0..n-1 in every stage' if not broken else f'NOT contiguous in stages {broken}'}")


if __name__ == "__main__":
    main()
