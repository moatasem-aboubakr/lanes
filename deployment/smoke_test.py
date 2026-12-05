"""End-to-end smoke test for a running Lanes deployment (used by CI against the Docker image).

    python deployment/smoke_test.py http://localhost:8000 [--timeout 90]

Waits for the health check, then walks through the main user journey over real HTTP with a cookie jar:
register -> create a project -> create a task due today, assigned to oneself -> read it through the JSON API
-> move it with the JSON API (CSRF header) -> open Home in several tabs at once (one due reminder) -> export
CSV -> sign out. Standard library only, so it runs anywhere Python 3.10+ runs.
Over plain HTTP the server must run with LANES_INSECURE_COOKIES=1 (secure cookies are not sent over HTTP).
"""
import argparse
import http.cookiejar
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date

CSRF_FIELD = re.compile(r'name="csrf_token" value="([^"]+)"')
CSRF_META = re.compile(r'<meta name="csrf-token" content="([^"]+)"')


class SmokeTestFailure(Exception):
    pass


class Client:
    def __init__(self, base_url: str):
        self.base = base_url.rstrip("/")
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(self, path, data=None, json_body=None, headers=None):
        """Returns (status, final_url, headers, body_text); redirects are followed."""
        headers = dict(headers or {})
        body = None
        if json_body is not None:
            body = json.dumps(json_body).encode()
            headers["Content-Type"] = "application/json"
        elif data is not None:
            body = urllib.parse.urlencode(data).encode()
        req = urllib.request.Request(self.base + path, data=body, headers=headers)
        try:
            with self.opener.open(req, timeout=15) as resp:
                return resp.status, resp.geturl(), resp.headers, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as err:
            return err.code, err.geturl(), err.headers, err.read().decode("utf-8", "replace")

    def path_of(self, url: str) -> str:
        return urllib.parse.urlsplit(url).path


def check(condition, message):
    if not condition:
        raise SmokeTestFailure(message)


def csrf_from(html: str) -> str:
    match = CSRF_FIELD.search(html) or CSRF_META.search(html)
    check(match, "no CSRF token found in the page")
    return match.group(1)


def open_at_once(client: Client, path: str, tabs: int) -> list[int]:
    """GET ``path`` from ``tabs`` threads that start together, like browser tabs restored at start-up."""
    start = threading.Barrier(tabs)
    statuses = []

    def tab():
        start.wait()
        statuses.append(client.request(path)[0])

    threads = [threading.Thread(target=tab) for _ in range(tabs)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return statuses


def wait_until_healthy(client: Client, timeout: float):
    deadline = time.monotonic() + timeout
    last_error = "no response"
    while time.monotonic() < deadline:
        try:
            status, _, _, body = client.request("/healthz")
            if status == 200 and json.loads(body) == {"status": "ok"}:
                return
            last_error = f"HTTP {status}: {body[:120]}"
        except (urllib.error.URLError, ConnectionError, TimeoutError, json.JSONDecodeError) as err:
            last_error = str(err)
        time.sleep(1.5)
    raise SmokeTestFailure(f"/healthz never became healthy within {timeout:.0f}s ({last_error})")


def run(base_url: str, timeout: float):
    client = Client(base_url)
    step = 0

    def ok(message):
        nonlocal step
        step += 1
        print(f"  [{step:02d}] ok  {message}")

    print(f"Smoke testing {base_url}")
    wait_until_healthy(client, timeout)
    ok("GET /healthz -> {\"status\": \"ok\"}")

    status, _, headers, html = client.request("/register")
    check(status == 200, f"GET /register returned {status}")
    check(headers.get("X-Content-Type-Options") == "nosniff", "X-Content-Type-Options header missing")
    check("frame-ancestors" in (headers.get("Content-Security-Policy") or ""), "CSP frame-ancestors missing")
    ok("registration page served with security headers")

    email = f"smoke-{uuid.uuid4().hex[:10]}@example.com"
    password = "Smoke-test-123"
    status, url, _, html = client.request("/register", data={
        "csrf_token": csrf_from(html), "name": "Smoke Tester", "email": email,
        "password": password, "confirm": password})
    check(status == 200 and client.path_of(url) == "/home", f"registration did not reach /home ({status} {url})")
    ok(f"registered and signed in as {email}")

    status, _, _, html = client.request("/projects/new")
    check(status == 200, f"GET /projects/new returned {status}")
    status, url, _, html = client.request("/projects/new", data={
        "csrf_token": csrf_from(html), "name": "Smoke Test Project", "key": "SMK", "description": ""})
    match = re.fullmatch(r"/projects/(\d+)", client.path_of(url))
    check(status == 200 and match, f"project creation did not open the board ({status} {url})")
    project_id = int(match.group(1))
    stage_ids = [int(s) for s in re.findall(r'data-stage-id="(\d+)"', html)]
    check(len(stage_ids) >= 2, "the new board does not show its default stages")
    member = re.search(r'<option value="(\d+)"[^>]*>Smoke Tester</option>', html)  # the board's assignee filter
    check(member, "the board's assignee filter does not list the project's owner")
    ok(f"created project {project_id} with {len(stage_ids)} stages")

    status, url, _, html = client.request(f"/projects/{project_id}/tasks", data={
        "csrf_token": csrf_from(html), "title": "Smoke test task", "stage_id": stage_ids[0],
        "due_date": date.today().isoformat(), "assignees": member.group(1)})
    task_ids = [int(t) for t in re.findall(r'data-task-id="(\d+)"', html)]
    check(status == 200 and task_ids, f"task creation failed ({status} {url})")
    task_id = task_ids[0]
    ok(f"created task {task_id}, due today and assigned to the smoke tester")

    status, _, _, body = client.request(f"/api/tasks/{task_id}")
    check(status == 200 and json.loads(body).get("title") == "Smoke test task", f"GET /api/tasks returned {status}")
    ok("read the task through the JSON API")

    token = csrf_from(html)
    status, _, _, body = client.request(f"/api/tasks/{task_id}/move", json_body={
        "stage_id": stage_ids[1], "position": 0}, headers={"X-CSRFToken": token, "Accept": "application/json"})
    check(status == 200, f"POST /api/tasks/{task_id}/move returned {status}: {body[:200]}")
    ok("moved the task to the next stage through the JSON API")

    tabs = 4
    statuses = open_at_once(client, "/home", tabs)
    check(statuses == [200] * tabs, f"opening Home in {tabs} tabs at once returned {statuses}")
    status, _, _, html = client.request("/notifications")
    reminders = html.count("“Smoke test task” is")  # "SMK-1 “Smoke test task” is due today"
    check(status == 200 and reminders == 1, f"expected one due reminder after Home in {tabs} tabs, got {reminders}")
    ok(f"opened Home in {tabs} tabs at once: exactly one due reminder")

    status, _, headers, body = client.request(f"/projects/{project_id}/export.csv")
    check(status == 200 and "text/csv" in (headers.get("Content-Type") or ""), f"CSV export returned {status}")
    check("Smoke test task" in body, "the CSV export does not contain the task")
    ok("downloaded the CSV export")

    status, url, _, _ = client.request("/logout", data={"csrf_token": token})
    check(status == 200, f"sign-out returned {status}")
    status, url, _, _ = client.request("/home")
    check(client.path_of(url) == "/login", "after sign-out /home should redirect to the sign-in page")
    ok("signed out; protected pages redirect to sign-in")
    print(f"PASS: {step} checks against {base_url}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("base_url")
    parser.add_argument("--timeout", type=float, default=90, help="seconds to wait for /healthz")
    args = parser.parse_args()
    try:
        run(args.base_url, args.timeout)
    except SmokeTestFailure as failure:
        print(f"FAIL: {failure}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
