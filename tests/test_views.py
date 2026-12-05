"""End-to-end HTTP checks: every page renders, errors are handled (NFR-04),
security headers/cookies and CSRF (NFR-02), responsive markup (NFR-03)."""
import pytest

from app import create_app
from extensions import db
from services import stage_service, task_service
from conftest import login


def test_public_pages(client):
    for path in ("/", "/login", "/register"):
        assert client.get(path).status_code == 200
    assert client.get("/healthz").get_json() == {"status": "ok"}


def test_health_check_reports_unavailable_database(client, monkeypatch):
    """The platform's health check gets a JSON 503 when the database does not answer."""
    import repositories
    monkeypatch.setattr(repositories, "ping", lambda: False)
    response = client.get("/healthz")
    assert response.status_code == 503 and response.get_json() == {"status": "unavailable"}


def test_all_member_pages_render(client, team):
    project, owner = team["project"], team["owner"]
    task = task_service.create_task(owner, project, "Render me", assignee_ids=[owner.id])
    task_service.add_subtask(owner, task, "Sub")
    task_service.add_comment(owner, task, "Hi @adam")
    login(client, owner.email)
    pid = project.id
    pages = ["/home", "/my-tasks", "/my-tasks?done=1", "/search?q=render", "/notifications", "/profile",
             "/projects/new", f"/projects/{pid}", f"/projects/{pid}?task={task.id}", f"/projects/{pid}?q=x&priority=high",
             f"/projects/{pid}/activity", f"/projects/{pid}/activity?type=task", f"/projects/{pid}/insights",
             f"/projects/{pid}/settings", "/admin"]
    for path in pages:
        response = client.get(path)
        assert response.status_code == 200, path
    board = client.get(f"/projects/{pid}?task={task.id}").get_data(as_text=True)
    assert 'class="drawer"' in board and "Render me" in board and '<span class="mention">@adam</span>' in board


def test_viewer_sees_read_only_board(client, team):
    task_service.create_task(team["owner"], team["project"], "Card")
    login(client, team["viewer"].email)
    html = client.get(f"/projects/{team['project'].id}").get_data(as_text=True)
    assert 'draggable="true"' not in html and "Add task" not in html and "read-only" in html


def test_full_task_lifecycle_over_http(logged_in, project):
    pid = project.id
    response = logged_in.post(f"/projects/{pid}/tasks", data={"title": "HTTP task", "priority": "high"})
    assert response.status_code == 302
    task = project.tasks[0]
    logged_in.post(f"/tasks/{task.id}", data={"title": "HTTP task v2", "priority": "low", "due_date": "2031-05-01",
                                               "description": "desc", "stage_id": project.stages[2].id})
    assert task.title == "HTTP task v2" and task.is_done
    logged_in.post(f"/tasks/{task.id}/subtasks", data={"title": "step"})
    logged_in.post(f"/tasks/{task.id}/subtasks/{task.subtasks[0].id}/toggle")
    assert task.subtasks[0].is_done
    logged_in.post(f"/tasks/{task.id}/comments", data={"body": "looks good"})
    assert len(task.comments) == 1
    logged_in.post(f"/tasks/{task.id}/archive", data={"archived": "1"})
    assert task.is_archived
    logged_in.post(f"/tasks/{task.id}/delete")
    assert project.tasks == []


def test_project_settings_over_http(logged_in, project, make_user):
    pid = project.id
    friend = make_user(email="friend@lanes.test")
    logged_in.post(f"/projects/{pid}/members", data={"email": friend.email, "role": "member"})
    assert project.membership_for(friend).role == "member"
    logged_in.post(f"/projects/{pid}/stages", data={"name": "QA", "wip_limit": "2"})
    assert any(s.name == "QA" and s.wip_limit == 2 for s in project.stages)
    logged_in.post(f"/projects/{pid}/labels", data={"name": "Ops", "color": "#2f8a5b"})
    assert any(lbl.name == "Ops" for lbl in project.labels)
    logged_in.post(f"/projects/{pid}/settings/general", data={"name": "Renamed", "key": "REN", "description": ""})
    assert project.name == "Renamed"


def test_errors_are_friendly(logged_in, team, make_user):
    assert logged_in.get("/projects/9999").status_code == 404
    assert logged_in.get("/does-not-exist").status_code == 404
    assert b"Error 404" in logged_in.get("/does-not-exist").data
    assert logged_in.get("/api/tasks/9999").get_json() == {"error": "Task not found."}
    # validation error on POST becomes a flash message + redirect, not a crash
    response = logged_in.post(f"/projects/{team['project'].id}/tasks", data={"title": ""},
                              headers={"Referer": "/home"})
    assert response.status_code == 302


@pytest.mark.parametrize("big", [2**31, 2**63])
def test_ids_beyond_the_integer_range_are_not_found(logged_in, team, big):
    """Regression: 2**63 overflowed SQLite (a 500) and 2**31 raises DataError on PostgreSQL."""
    project, owner = team["project"], team["owner"]
    task = task_service.create_task(owner, project, "Real task")
    pid, tid, todo = project.id, task.id, task.stage_id
    requests = [
        ("GET", f"/projects/{big}", None),
        ("GET", f"/projects/{big}/settings", None),
        ("POST", f"/projects/{big}/tasks", {"title": "Lost"}),
        ("GET", f"/api/tasks/{big}", None),
        ("POST", f"/tasks/{big}", {"title": "Lost"}),
        ("POST", f"/tasks/{tid}", {"title": "Lost", "stage_id": big}),
        ("POST", f"/tasks/{tid}/subtasks/{big}/toggle", None),
        ("POST", f"/tasks/{tid}/comments/{big}/delete", None),
        ("POST", f"/projects/{pid}/stages/{big}", {"name": "Lost"}),
        ("POST", f"/projects/{pid}/stages/{todo}/delete", {"move_to": big}),
        ("POST", f"/projects/{pid}/labels/{big}/delete", None),
        ("POST", f"/projects/{pid}/members/{big}/role", {"role": "viewer"}),
        ("POST", f"/projects/{pid}/members/{big}/remove", None),
        ("POST", f"/admin/users/{big}/active", {"active": "0"}),
        ("POST", f"/admin/users/{big}/admin", {"admin": "1"}),
    ]
    for method, path, form in requests:
        response = logged_in.open(path, method=method, data=form, headers={"Accept": "application/json"})
        assert response.status_code == 404, path
    moved = logged_in.post(f"/api/tasks/{tid}/move", json={"stage_id": big, "position": big})
    assert moved.status_code == 404 and moved.get_json() == {"error": "Stage not found."}
    # As filters they are no ids (1 to 2**31 - 1), so they are ignored like any other value that is no id.
    for path in (f"/projects/{pid}?assignee={big}", f"/projects/{pid}?label={big}",
                 f"/projects/{pid}/activity?actor={big}", f"/search?q=task&assignee={big}"):
        response = logged_in.get(path)
        assert response.status_code == 200 and b"Real task" in response.data.split(b"<main", 1)[1], path
    response = logged_in.get(f"/projects/{pid}?task={big}")
    assert response.status_code == 200 and b'class="drawer"' not in response.data
    assert logged_in.post("/notifications/read", data={"id": big}).status_code == 302


def test_task_edit_is_not_saved_when_its_stage_move_is_refused(logged_in, project, owner):
    """The edit form's fields and its stage are one unit of work: a move refused by a WIP limit saves nothing."""
    doing = next(s for s in project.stages if s.name == "In Progress")
    stage_service.update_stage(owner, project, doing.id, doing.name, 1)
    task_service.create_task(owner, project, "Fills the column", doing.id)
    task = task_service.create_task(owner, project, "Original title")
    response = logged_in.post(f"/tasks/{task.id}", data={"title": "Changed title", "priority": "urgent",
                                                         "stage_id": doing.id}, follow_redirects=True)
    assert "has reached its WIP limit" in response.get_data(as_text=True)
    assert (task.title, task.priority, task.stage.name) == ("Original title", "medium", "To Do")


def test_archived_project_listed_for_restore(logged_in, project, owner):
    from services import project_service
    project_service.set_archived(owner, project, True)
    html = logged_in.get("/home").get_data(as_text=True)
    assert "1 archived project" in html and f"/projects/{project.id}/settings#danger" in html


def test_stale_task_link_shows_board(logged_in, project, owner):
    task = task_service.create_task(owner, project, "Short lived")
    task_service.delete_task(owner, task)
    response = logged_in.get(f"/projects/{project.id}?task={task.id}")
    assert response.status_code == 200 and b'class="drawer"' not in response.data


def test_malformed_task_link_shows_board(logged_in, project, owner):
    """A superscript "²" passed the old isdigit() check and then crashed int(): a 500 instead of the board."""
    task_service.create_task(owner, project, "Card")
    for value in ("%C2%B2", "-1", "%2B1"):
        response = logged_in.get(f"/projects/{project.id}?task={value}")
        assert response.status_code == 200 and b'class="drawer"' not in response.data, value


def test_non_admin_cannot_open_admin(client, team):
    login(client, team["member"].email)
    assert client.get("/admin").status_code == 403


def test_csrf_enforced_when_enabled(team):
    app = create_app("testing")
    app.config["WTF_CSRF_ENABLED"] = True
    with app.app_context():
        db.create_all()
        client = app.test_client()
        response = client.post("/login", data={"email": "x@y.z", "password": "nope"})
        assert response.status_code in (302, 400)
        assert b"Incorrect" not in response.data      # request never reached the controller
        db.session.remove()
        db.engine.dispose()


def test_responsive_meta_and_secure_cookie_flags(client, app):
    html = client.get("/login").get_data(as_text=True)
    assert 'name="viewport"' in html
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"


def test_xss_is_escaped(logged_in, project, owner):
    task = task_service.create_task(owner, project, "<script>alert(1)</script>")
    task_service.add_comment(owner, task, "<img src=x onerror=alert(1)>")
    html = logged_in.get(f"/projects/{project.id}?task={task.id}").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html and "<img src=x" not in html


def test_production_refuses_default_secret_key(monkeypatch):
    """NFR-02 / NFR-06: production must be configured with its own SECRET_KEY."""
    import pytest
    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app("production")
    monkeypatch.setenv("SECRET_KEY", "dev-only-change-me")
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app("production")


def test_fresh_install_has_no_sample_content(client):
    """The app ships empty: no demo users, projects or fake tasks on any public page."""
    import re
    from models import Project, Task, User
    assert User.query.count() == 0 and Project.query.count() == 0 and Task.query.count() == 0
    for path in ("/", "/login", "/register"):
        html = client.get(path).get_data(as_text=True)
        assert not re.search(r"\b[A-Z]{2,6}-\d+\b", html), path          # no task codes such as WEB-12
    client.post("/register", data={"name": "First Person", "email": "first@lanes.test",
                                   "password": "Password123", "confirm": "Password123"})
    home = client.get("/home").get_data(as_text=True)
    assert "Start your first project" in home


def test_sidebar_lists_only_my_projects(logged_in, project, make_user):
    from services import project_service
    other = make_user()
    project_service.create_project(other, "Someone Else's Board", key="ELSE")
    html = logged_in.get("/home").get_data(as_text=True)
    assert f'href="/projects/{project.id}"' in html and project.name in html
    assert "Someone Else" not in html
