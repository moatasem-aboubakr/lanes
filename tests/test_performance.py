"""NFR-01 Performance: key pages respond within 2 s and moves within 0.5 s
with a realistic board of 200 tasks, 6 members and comments; pages do not run N+1 queries."""
import time
from datetime import date, timedelta

from extensions import db
from models import Project, Role, User
from services import auth_service, project_service, stage_service, task_service
from conftest import PASSWORD, count_queries, login

PAGE_BUDGET_S = 2.0
MOVE_BUDGET_S = 0.5


def _fill(team, n=200):
    project, owner = team["project"], team["owner"]
    members = [team[r].id for r in ("owner", "admin", "member")]
    stages = [s.id for s in project.stages if s.wip_limit is None]
    for i in range(n):
        task = task_service.create_task(owner, project, f"Task {i}", stages[i % len(stages)],
                                        priority=["low", "medium", "high", "urgent"][i % 4],
                                        assignee_ids=[members[i % 3]])
        if i % 10 == 0:
            task_service.add_comment(owner, task, "Progress update")
    return project


def _timed(client, path):
    start = time.perf_counter()
    response = client.get(path)
    return response, time.perf_counter() - start


def test_board_and_dashboards_under_two_seconds(client, team):
    project = _fill(team)
    login(client, team["owner"].email)
    for path in (f"/projects/{project.id}", f"/projects/{project.id}/insights", f"/projects/{project.id}/activity",
                 "/home", "/my-tasks", "/search?q=Task"):
        response, elapsed = _timed(client, path)
        assert response.status_code == 200
        assert elapsed < PAGE_BUDGET_S, f"{path} took {elapsed:.2f}s"


def _grow(project_id, owner_id, tasks, members):
    """Add ``tasks`` tasks with everything the pages show (labels, two assignees, a due date, a checklist item
    and a teammate's comment), then ``members`` new members without tasks. Returns the last task's id."""
    project, owner = db.session.get(Project, project_id), db.session.get(User, owner_id)
    teammates = [m.user for m in project.memberships if m.role in (Role.MEMBER, Role.ADMIN)]
    stages = [s.id for s in project.stages if s.wip_limit is None]
    labels = [label.id for label in project.labels]
    for i in range(tasks):
        teammate = teammates[i % len(teammates)]
        task = task_service.create_task(owner, project, f"Task {i}", stages[i % len(stages)],
                                        due_date=(date.today() + timedelta(days=i % 3)).isoformat(),
                                        assignee_ids=[owner.id, teammate.id], label_ids=labels[:1 + i % 3])
        task_service.add_subtask(owner, task, "Step")
        task_service.add_comment(teammate, task, "Progress update")
    for _ in range(members):
        email = f"newcomer{len(project.memberships)}@lanes.test"
        project_service.add_member(owner, project, auth_service.register("New Member", email, PASSWORD).email)
    return task.id


def _queries(app, client, path) -> int:
    """SQL statements for one request in an app context of its own, so with a fresh session as in production."""
    with app.app_context(), count_queries() as statements:
        response = client.get(path)
    assert response.status_code == 200, path
    return len(statements)


def test_pages_run_the_same_number_of_queries_however_big_the_project(app, client, team):
    """No N+1 queries: the board (also with a task open), search, My tasks and Home cost as many queries
    with 3 tasks and 4 members as with 12 tasks and 6 members."""
    project_id, owner_id = team["project"].id, team["owner"].id
    login(client, team["owner"].email)

    def measure(open_task_id):
        pages = {"board": f"/projects/{project_id}", "open task": f"/projects/{project_id}?task={open_task_id}",
                 "search": "/search?q=Task", "my tasks": "/my-tasks", "home": "/home"}
        _queries(app, client, "/home")               # the first visit to Home creates the due-date reminders
        return {name: _queries(app, client, path) for name, path in pages.items()}

    small = measure(_grow(project_id, owner_id, tasks=3, members=0))
    large = measure(_grow(project_id, owner_id, tasks=9, members=2))
    assert large == small


def test_a_move_counts_every_stage_s_tasks_with_one_query(app, client, team):
    """Found in the refactor: the move API loaded each stage's tasks with a query of its own to report the
    column counters, so every stage of the board added a query to every move."""
    project, owner = team["project"], team["owner"]
    todo, doing = (next(s for s in project.stages if s.name == name) for name in ("To Do", "In Progress"))
    task = task_service.create_task(owner, project, "Moving", todo.id)
    login(client, owner.email)

    def move(stage_id) -> int:
        with app.app_context(), count_queries() as statements:
            response = client.post(f"/api/tasks/{task.id}/move", json={"stage_id": stage_id, "position": 0})
        assert response.status_code == 200 and len(response.get_json()["stage_counts"]) == len(project.stages)
        return len(statements)

    with_three_stages = move(doing.id)
    move(todo.id)
    for name in ("Review", "QA", "Staging", "Beta", "Release", "Docs"):
        stage_service.add_stage(owner, project, name)
    assert move(doing.id) == with_three_stages


def test_move_under_half_a_second(client, team):
    project = _fill(team)
    login(client, team["owner"].email)
    task = project.tasks[0]
    target = next(s for s in project.stages if s.is_done)
    start = time.perf_counter()
    response = client.post(f"/api/tasks/{task.id}/move", json={"stage_id": target.id, "position": 0})
    elapsed = time.perf_counter() - start
    assert response.status_code == 200
    assert elapsed < MOVE_BUDGET_S, f"move took {elapsed:.3f}s"
