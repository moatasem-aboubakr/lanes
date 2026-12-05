"""NFR-02 and NFR-04 at the HTTP boundary: redirects that stay on the site, security headers with a per-request
CSP nonce, JSON answers for the API, a friendly 413 and the refusal of NUL characters."""
import re
from urllib.parse import parse_qs, urlsplit

import pytest

import repositories
from app import create_app
from controllers.navigation import back_or, safe_next
from models import User
from services import task_service
from conftest import PASSWORD, login

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}
CSP = ("default-src 'self'; script-src 'self' 'nonce-{nonce}'; "
       "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; "
       "img-src 'self' data:; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'self'; "
       "object-src 'none'")


@pytest.fixture()
def new_client():
    """Builds a test client of a new app with the given config overrides. Such an app has no outer app
    context, so each of its requests runs in an app context of its own, as in production."""
    apps = []

    def build(**overrides):
        apps.append(create_app("testing", overrides))
        return apps[-1].test_client()

    yield build
    for app in apps:
        with app.app_context():
            repositories.dispose()


# ---------------------------------------------------------------- redirects
@pytest.mark.parametrize("target", [
    None, "", "home", "https://evil.example/", "//evil.example/", "///evil.example/", "/\\evil.example/",
    "\\\\evil.example/", "/x\\y", "/\t/evil.example/", "/home\r\nSet-Cookie: a=b", "/home\x7f",
    "javascript:alert(1)", "http:/evil.example", "/logout", "/no-such-page", "/projects//1",
    # /static/<path:filename> matches any path, so only the check for control characters refuses these: urlsplit
    # drops the CR and LF before the route is matched (the redirect would then fail with a 500), and keeps DEL.
    "/static/x\r\nSet-Cookie: a=b", "/static/\x7fx"])
def test_safe_next_refuses_what_leaves_the_site_or_is_no_page(app, target):
    with app.test_request_context("/"):
        assert safe_next(target, "/fallback") == "/fallback"


def test_sign_in_never_redirects_to_a_static_path_with_control_characters(client, owner):
    for target in ("/static/x\r\nSet-Cookie: a=b", "/static/\x7fx"):
        response = client.post("/login", query_string={"next": target},
                               data={"email": owner.email, "password": PASSWORD})
        assert response.status_code == 302 and response.headers["Location"] == "/home", repr(target)
        client.post("/logout")


@pytest.mark.parametrize("target", ["/", "/home", "/search?q=First&archived=1", "/projects/7?task=3#comments"])
def test_safe_next_keeps_pages_of_this_site(app, target):
    with app.test_request_context("/"):
        assert safe_next(target, "/fallback") == target


@pytest.mark.parametrize("referrer, expected", [
    ("http://localhost/projects/7?q=x", "/projects/7?q=x"), ("https://localhost/home", "/home"),
    ("https://evil.example/home", "/fallback"), ("ftp://localhost/home", "/fallback"),
    ("http://localhost//evil.example/", "/fallback"), ("/home", "/fallback"), (None, "/fallback")])
def test_back_or_returns_only_to_pages_of_this_site(app, referrer, expected):
    with app.test_request_context("/", headers={"Referer": referrer} if referrer else {}):
        assert back_or("/fallback") == expected


def test_a_refused_form_never_follows_a_foreign_referrer(logged_in, project):
    """Regression: an error redirect went to whatever the Referer header named, even another site."""
    board = f"/projects/{project.id}?q=x"
    for referrer, expected in (("https://evil.example/phish", "/home"), (f"http://localhost{board}", board)):
        response = logged_in.post(f"/projects/{project.id}/tasks", data={"title": ""}, headers={"Referer": referrer})
        assert response.status_code == 302 and response.headers["Location"] == expected


def test_a_failed_csrf_check_never_follows_a_foreign_referrer(new_client):
    client = new_client(WTF_CSRF_ENABLED=True)
    response = client.post("/login", data={"email": "x@y.z", "password": "nope"},
                           headers={"Referer": "https://evil.example/phish"})
    assert response.status_code == 302 and response.headers["Location"] == "/home"


@pytest.mark.parametrize("target, expected", [
    ("/my-tasks", "/my-tasks"), ("//evil.example/", "/notifications"), ("/\\evil.example/", "/notifications"),
    ("https://evil.example/", "/notifications")])
def test_marking_notifications_read_redirects_only_within_the_site(logged_in, target, expected):
    """Regression: every value starting with "/" was followed, so "//evil.example/" left the site."""
    response = logged_in.post("/notifications/read", data={"next": target})
    assert response.status_code == 302 and response.headers["Location"] == expected


# ---------------------------------------------------------------- headers and CSP
def _csp_nonce(response) -> str:
    """Check the security headers of ``response``; returns the nonce of its Content-Security-Policy."""
    for name, value in SECURITY_HEADERS.items():
        assert response.headers.get(name) == value, name
    policy = response.headers["Content-Security-Policy"]
    nonce = re.search(r"'nonce-([^']+)'", policy).group(1)
    assert policy == CSP.format(nonce=nonce)
    return nonce


def _check_page(response) -> None:
    """The policy allows the page's scripts: every inline script carries the response's nonce, and no element
    has an inline event handler (the policy blocks those)."""
    nonce = _csp_nonce(response)
    html = response.get_data(as_text=True)
    scripts = re.findall(r"<script\b([^>]*)>", html)
    assert scripts and all("src=" in attributes or f'nonce="{nonce}"' in attributes for attributes in scripts)
    assert not re.search(r"<[a-z][^>]*\son[a-z]+\s*=", html, re.IGNORECASE)


def test_every_page_sends_the_security_headers_and_a_fresh_csp_nonce(client, team):
    """Regression: no security header was sent, and the fonts link loaded with an inline onload handler."""
    project, owner = team["project"], team["owner"]
    task = task_service.create_task(owner, project, "Render me")
    task_service.add_comment(owner, task, "<img src=x onerror=alert(1)>")
    for path in ("/", "/login", "/register"):
        _check_page(client.get(path))
    login(client, owner.email)
    pid = project.id
    for path in ("/home", "/my-tasks", "/search?q=render", "/notifications", "/profile", "/projects/new",
                 f"/projects/{pid}", f"/projects/{pid}?task={task.id}", f"/projects/{pid}/activity",
                 f"/projects/{pid}/insights", f"/projects/{pid}/settings", "/admin", "/does-not-exist"):
        _check_page(client.get(path))
    static = client.get("/static/css/app.css")
    for response in (client.get(f"/api/tasks/{task.id}"), client.get("/healthz"), static):
        _csp_nonce(response)
    static.close()


def test_each_response_gets_its_own_csp_nonce(new_client):
    client = new_client()
    assert _csp_nonce(client.get("/login")) != _csp_nonce(client.get("/login"))


def test_hsts_is_sent_only_when_cookies_are_secure(client, new_client):
    assert "Strict-Transport-Security" not in client.get("/login").headers
    secure = new_client(SESSION_COOKIE_SECURE=True)
    assert secure.get("/login").headers["Strict-Transport-Security"] == "max-age=31536000; includeSubDomains"


# ---------------------------------------------------------------- task ids cannot be probed
def test_a_non_member_cannot_tell_which_task_ids_exist(client, project, owner, make_user):
    """Regression: an existing task of another team's project answered "Project not found.", a missing one "Task
    not found.", so an outsider could list which task ids exist (FR-06)."""
    task = task_service.create_task(owner, project, "Secret roadmap")
    outsider = make_user("Otto Outsider", "otto@lanes.test")
    login(client, outsider.email)
    json = {"Accept": "application/json"}
    for task_id in (task.id, task.id + 1000):
        for response in (client.get(f"/api/tasks/{task_id}"),
                         client.post(f"/tasks/{task_id}/comments", data={"body": "hi"}, headers=json),
                         client.post(f"/api/tasks/{task_id}/move", json={"stage_id": task.stage_id, "position": 0})):
            assert response.status_code == 404 and response.get_json() == {"error": "Task not found."}
    board = client.get(f"/projects/{project.id}?task={task.id}")
    assert board.status_code == 404 and b"Secret roadmap" not in board.data
    assert task.comments == []


# ---------------------------------------------------------------- unauthenticated API
def test_the_api_answers_anonymous_requests_with_a_json_401(client, project, owner):
    """Regression: the board's fetch() was redirected to the HTML sign-in page instead of getting an error."""
    task = task_service.create_task(owner, project, "Card")
    for response in (client.get(f"/api/tasks/{task.id}"),
                     client.post(f"/api/tasks/{task.id}/move", json={"stage_id": task.stage_id, "position": 0}),
                     client.get("/home", headers={"Accept": "application/json"})):
        assert response.status_code == 401 and response.get_json() == {"error": "Sign in required."}
    page = client.get("/home")
    location = urlsplit(page.headers["Location"])
    assert page.status_code == 302 and location.path == "/login" and parse_qs(location.query) == {"next": ["/home"]}


# ---------------------------------------------------------------- request size
def test_a_too_large_request_gets_a_friendly_answer(logged_in, project, owner):
    """Regression: a body over MAX_CONTENT_LENGTH got Werkzeug's bare 413 page, even the board's fetch()."""
    task = task_service.create_task(owner, project, "Card")
    big = "x" * logged_in.application.config["MAX_CONTENT_LENGTH"]
    board = f"/projects/{project.id}"
    response = logged_in.post(f"/tasks/{task.id}/comments", data={"body": big},
                              headers={"Referer": f"http://localhost{board}"})
    assert response.status_code == 302 and response.headers["Location"] == board
    assert "too large" in logged_in.get(board).get_data(as_text=True)
    response = logged_in.post(f"/api/tasks/{task.id}/move", data=f'{{"note": "{big}"}}',
                              content_type="application/json")
    assert response.status_code == 413 and "too large" in response.get_json()["error"]
    assert task.comments == []


# ---------------------------------------------------------------- NUL characters
def test_nul_characters_in_the_sign_in_and_registration_forms_are_refused(client, owner):
    """Regression: PostgreSQL text cannot hold U+0000, so these requests were 500s in production;
    SQLite stores the character, which hid the problem in development and tests."""
    response = client.post("/login", data={"email": "owner\x00@lanes.test", "password": PASSWORD})
    assert response.status_code == 400 and "NUL" in response.get_data(as_text=True)
    response = client.post("/register", data={"name": "Nul\x00Name", "email": "nul@lanes.test",
                                              "password": PASSWORD, "confirm": PASSWORD})
    assert response.status_code == 400 and User.query.count() == 1


def test_nul_characters_are_refused_in_every_form_query_and_json_value(logged_in, project, owner):
    task = task_service.create_task(owner, project, "Card")
    for response in (logged_in.get("/search?q=%00"),
                     logged_in.get(f"/projects/{project.id}/activity?type=task%00"),
                     logged_in.post("/profile", data={"name": "Olivia\x00", "avatar_color": ""}),
                     logged_in.post(f"/projects/{project.id}/tasks", data={"title": "Card", "description\x00": "x"}),
                     logged_in.post(f"/tasks/{task.id}/comments", data={"body": "hi\x00there"})):
        assert response.status_code == 400
    response = logged_in.post(f"/api/tasks/{task.id}/move",
                              json={"stage_id": task.stage_id, "position": 0, "note": [{"text": "a\x00"}]})
    assert response.status_code == 400 and "NUL" in response.get_json()["error"]
    assert owner.name == "Olivia Owner" and task.comments == [] and len(project.tasks) == 1
