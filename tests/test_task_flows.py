"""Task flows through the browser's forms: the task panel's actions keep the board's filters (FR-18), a task
can be created with its assignees and details (UC-12 alternative flow 1a), and cards can be reordered within
their column without a mouse (FR-12, NFR-03). Every form works without JavaScript."""
import re
from datetime import date, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest

from extensions import db
from services import project_service, stage_service, task_service
from conftest import login


def stage(project, name):
    return next(s for s in project.stages if s.name == name)


def actions(page: str) -> dict[str, str]:
    """The page's form actions by path, each with its query string."""
    found = {}
    for action in re.findall(r'<form method="post" action="([^"]+)"', page):
        action = action.replace("&amp;", "&")
        found[action.partition("?")[0]] = action
    return found


def query(location: str) -> dict[str, list[str]]:
    return parse_qs(urlsplit(location).query)


# ---------------------------------------------------------------- filters after panel actions
def test_every_panel_action_returns_to_the_board_with_its_filters(logged_in, team):
    """Regression: every action of the task panel (and the column's quick add) came back to the
    unfiltered board, so the filters had to be chosen again after each save, comment or checklist tick."""
    project, owner = team["project"], team["owner"]
    pid = project.id
    task = task_service.create_task(owner, project, "Filtered", priority="high", assignee_ids=[owner.id])
    item = task_service.add_subtask(owner, task, "Step")
    comment = task_service.add_comment(owner, task, "First")
    page = logged_in.get(f"/projects/{pid}?assignee=me&priority=high&task={task.id}").get_data(as_text=True)
    forms = actions(page)
    filters = {"assignee": ["me"], "priority": ["high"]}
    open_panel = {**filters, "task": [str(task.id)]}
    expected = [  # (form, its data, query of the board it returns to, section of the panel shown)
        (f"/tasks/{task.id}/subtasks", {"title": "Next"}, open_panel, "checklist"),
        (f"/tasks/{task.id}/subtasks/{item.id}/toggle", {}, open_panel, "checklist"),
        (f"/tasks/{task.id}/subtasks/{item.id}/delete", {}, open_panel, "checklist"),
        (f"/tasks/{task.id}/comments", {"body": "Second"}, open_panel, "comments"),
        (f"/tasks/{task.id}/comments/{comment.id}/delete", {}, open_panel, "comments"),
        (f"/tasks/{task.id}/reorder", {"move": "top"}, open_panel, "task-order"),
        (f"/tasks/{task.id}", {"title": "Filtered", "priority": "low", "assignees": [owner.id],
                               "version": task.version}, open_panel, ""),
        (f"/tasks/{task.id}/archive", {"archived": "1"}, filters, ""),
        (f"/projects/{pid}/tasks", {"title": "Quick", "stage_id": task.stage_id}, filters, ""),
    ]
    for path, data, board_query, section in expected:
        response = logged_in.post(forms[path], data=data)
        location = urlsplit(response.headers["Location"])
        assert response.status_code == 302 and location.path == f"/projects/{pid}", path
        assert (query(response.headers["Location"]), location.fragment) == (board_query, section), path
    assert task.priority == "low" and task.is_archived  # the form's own "priority" is not the filter's
    restored = logged_in.post(f"/tasks/{task.id}/archive?archived=1&priority=high", data={"archived": "0"})
    assert not task.is_archived and query(restored.headers["Location"]) == {
        "priority": ["high"], "archived": ["1"], "task": [str(task.id)]}
    deleted = logged_in.post(f"/tasks/{task.id}/delete?assignee=me", data={})
    assert deleted.headers["Location"] == f"/projects/{pid}?assignee=me"


def test_an_action_returns_only_to_its_own_board_with_only_known_filters(logged_in, project, owner):
    """The return target is built from the task and the filter keys, so no part of the request can send the
    browser elsewhere or carry other keys along."""
    task = task_service.create_task(owner, project, "Card")
    response = logged_in.post(f"/tasks/{task.id}/comments?next=//evil.example/&project_id=99&task=7&priority=high"
                              f"&_anchor=x&_external=1", data={"body": "hi"})
    assert response.headers["Location"] == f"/projects/{project.id}?priority=high&task={task.id}#comments"


# ---------------------------------------------------------------- creating a task with details
def test_every_column_links_to_the_full_add_task_form(logged_in, project):
    page = logged_in.get(f"/projects/{project.id}?priority=high").get_data(as_text=True)
    for column in project.stages:
        assert f'href="/projects/{project.id}/tasks/new?stage_id={column.id}&amp;priority=high"' in page


def test_a_task_is_created_with_its_assignees_labels_and_details(logged_in, team):
    """Regression: the only way to create a task took a title and a priority, so assignees could not be chosen
    with the new task (UC-12 alternative flow 1a) and were only notified after a second edit."""
    project, owner, member, admin = team["project"], team["owner"], team["member"], team["admin"]
    doing, bug = stage(project, "In Progress"), next(lbl for lbl in project.labels if lbl.name == "Bug")
    page = logged_in.get(f"/projects/{project.id}/tasks/new?stage_id={doing.id}&assignee=me")
    html = page.get_data(as_text=True)
    assert page.status_code == 200 and f'<option value="{doing.id}" selected>' in html
    for field in ('name="title"', 'name="priority"', 'name="due_date"', 'name="assignees"', 'name="labels"',
                  'name="description"'):
        assert field in html, field
    due = (date.today() + timedelta(days=3)).isoformat()
    form = {"title": "Fix login", "stage_id": doing.id, "priority": "high", "due_date": due,
            "assignees": [member.id, owner.id], "labels": [bug.id], "description": "Steps:\r\n1. Sign in"}
    response = logged_in.post(actions(html)[f"/projects/{project.id}/tasks/new"], data=form)
    task = next(t for t in project.tasks if t.title == "Fix login")
    assert response.headers["Location"] == f"/projects/{project.id}?assignee=me&task={task.id}"
    assert (task.stage, task.priority, task.due_date.isoformat(), task.labels) == (doing, "high", due, [bug])
    assert set(task.assignees) == {member, owner} and task.description == "Steps:\n1. Sign in"
    assert [n.kind for n in member.notifications if n.task == task] == ["assigned"]
    assert [n.kind for n in owner.notifications if n.task == task] == []          # not about one's own action
    assert [n.kind for n in admin.notifications if n.task == task] == []


def test_a_refused_new_task_keeps_what_was_typed(logged_in, team):
    project, member = team["project"], team["member"]
    doing = stage(project, "In Progress")
    stage_service.update_stage(team["owner"], project, doing.id, doing.name, 1)
    task_service.create_task(team["owner"], project, "Fills the column", doing.id)
    response = logged_in.post(f"/projects/{project.id}/tasks/new", data={
        "title": "Too many", "stage_id": doing.id, "priority": "urgent", "assignees": [member.id],
        "description": "Kept"})
    html = response.get_data(as_text=True)
    assert response.status_code == 400 and "has reached its WIP limit of 1" in html
    assert 'value="Too many"' in html and ">Kept</textarea>" in html and '<option value="urgent" selected>' in html
    assert re.search(rf'value="{member.id}" checked', html) and len(project.tasks) == 1


# ---------------------------------------------------------------- refused panel saves keep what was typed
def _task_form(page: str) -> str:
    return re.search(r'<form method="post" action="/tasks/\d+[^"]*" class="stack" id="task-form".*?</form>', page,
                     re.S).group(0)


def test_the_panel_offers_no_stage_at_its_wip_limit_and_a_refused_save_keeps_what_was_typed(logged_in, team):
    """The panel's Stage list offered "In Progress (1/1)", and choosing it refused the whole save; the panel then
    came back from the database, so the new title, description, priority and assignees were lost too."""
    project, owner, member = team["project"], team["owner"], team["member"]
    todo, doing, done = (stage(project, name) for name in ("To Do", "In Progress", "Done"))
    stage_service.update_stage(owner, project, doing.id, doing.name, 1)
    task_service.create_task(owner, project, "Fills the column", doing.id)
    task = task_service.create_task(owner, project, "Set up analytics")
    panel = _task_form(logged_in.get(f"/projects/{project.id}?task={task.id}").get_data(as_text=True))
    assert re.search(rf'<option value="{doing.id}"\s+disabled>In Progress \(1/1\)</option>', panel)
    assert re.search(rf'<option value="{done.id}"\s+>Done</option>', panel)              # other stages are offered
    typed = {"title": "Set up analytics (renamed)", "description": "Track sign-ups.\r\n" + "x" * 300,
             "priority": "urgent", "assignees": [member.id], "stage_id": doing.id, "version": task.version}
    response = logged_in.post(f"/tasks/{task.id}?priority=urgent", data=typed)  # say In Progress was free on load
    html = response.get_data(as_text=True)
    assert response.status_code == 400 and "“In Progress” has reached its WIP limit of 1" in html
    form = _task_form(html)
    assert 'id="task-form" data-unsaved' in form                     # closing the panel asks before losing it
    assert 'value="Set up analytics (renamed)"' in form and f">Track sign-ups.\n{'x' * 300}</textarea>" in form
    assert '<option value="urgent" selected>' in form and re.search(rf'value="{member.id}" checked', form)
    assert re.search(rf'<option value="{todo.id}" selected', form)  # the full stage stays unchosen
    assert f'name="version" value="{task.version}"' in form
    assert f'<form class="filterbar" method="get" action="/projects/{project.id}"' in html  # still the board's
    assert (task.title, task.description, task.priority, task.assignees) == ("Set up analytics", "", "medium", [])
    saved = logged_in.post(f"/tasks/{task.id}", data={**typed, "stage_id": todo.id})
    assert saved.status_code == 302 and (task.title, task.priority, task.assignees) == (
        "Set up analytics (renamed)", "urgent", [member])


def test_a_save_refused_because_a_teammate_changed_the_task_keeps_the_draft_beside_it(browser, team):
    """Regression: refusing a stale save threw away everything typed in the panel, a description of up to 5,000 characters
    included. The panel now shows the task as the teammate left it (so saving cannot undo their change unseen)
    and, beside it, what the refused save held, to apply again."""
    project, owner, member = team["project"], team["owner"], team["member"]
    todo, done = stage(project, "To Do"), stage(project, "Done")
    task = task_service.create_task(owner, project, "Release notes", assignee_ids=[member.id])
    olivia, mia = browser(), browser()
    login(olivia, owner.email)
    login(mia, member.email)
    opened = task.version
    assert mia.post(f"/api/tasks/{task.id}/move", json={"stage_id": done.id, "position": 0}).status_code == 200
    draft = "A long description Olivia typed while Mia worked"
    response = olivia.post(f"/tasks/{task.id}", data={
        "title": "Release notes", "stage_id": todo.id, "priority": "high", "due_date": "", "assignees": [member.id],
        "description": draft, "version": opened})
    html = response.get_data(as_text=True)
    assert response.status_code == 409 and "WEB-1 was changed by someone else while you were editing" in html
    notice = re.search(r'<div class="draft-notice".*?</dl>', html, re.S).group(0)
    assert f'<textarea class="textarea" rows="4" readonly aria-label="Your description">{draft}</textarea>' in notice
    assert "<dt>Priority</dt><dd>High</dd>" in notice and "<dt>Stage</dt><dd>To Do</dd>" in notice
    assert "<dt>Title</dt>" not in notice and "<dt>Assignees</dt>" not in notice      # what is the same as now
    form = _task_form(html)
    db.session.expire_all()                                           # read what the requests committed
    assert f'name="version" value="{task.version}"' in form and 'id="task-form" data-unsaved' in form
    assert re.search(rf'<option value="{done.id}" selected', form) and '<option value="medium" selected>' in form
    assert '></textarea>' in form                                     # the description as it is: still empty
    resaved = olivia.post(f"/tasks/{task.id}", data={"title": "Release notes", "stage_id": done.id,
                                                      "priority": "high", "assignees": [member.id],
                                                      "description": draft, "version": task.version})
    assert resaved.status_code == 302
    db.session.expire_all()
    assert (task.stage, task.priority, task.description) == (done, "high", draft)


def test_only_members_of_an_active_project_open_the_add_task_form(browser, team):
    project = team["project"]
    viewer, owner = browser(), browser()
    login(viewer, team["viewer"].email)
    login(owner, team["owner"].email)
    assert viewer.get(f"/projects/{project.id}/tasks/new").status_code == 403
    project_service.set_archived(team["owner"], project, True)
    response = owner.get(f"/projects/{project.id}/tasks/new")
    assert response.status_code == 400 and b"Archived projects are read-only" in response.data


# ---------------------------------------------------------------- reordering without a mouse
@pytest.fixture()
def column(project, owner):
    """To Do holding A, B, an archived X, C and D (positions 0 to 4)."""
    tasks = {title: task_service.create_task(owner, project, title) for title in "ABXCD"}
    task_service.set_archived(owner, tasks["X"], True)
    return tasks


def order(project):
    return "".join(t.title for t in sorted(stage(project, "To Do").tasks, key=lambda t: t.position))


@pytest.mark.parametrize("move, expected", [("up", "ACBXD"), ("top", "CABXD"), ("down", "ABXDC"),
                                            ("bottom", "ABXDC")])
def test_the_panel_moves_a_card_past_the_neighbouring_card_on_the_board(logged_in, project, column, move,
                                                                       expected):
    """Regression: a card's place in its column could only be changed by dragging it with a mouse. The panel's
    buttons step over the cards the board hides (the archived X), as a drop between visible cards does."""
    c = column["C"]
    page = logged_in.get(f"/projects/{project.id}?task={c.id}").get_data(as_text=True)
    assert re.findall(r'form="task-order-form" name="move" value="(\w+)"', page) == ["top", "up", "down", "bottom"]
    response = logged_in.post(actions(page)[f"/tasks/{c.id}/reorder"], data={"move": move})
    assert response.headers["Location"] == f"/projects/{project.id}?task={c.id}#task-order"
    assert order(project) == expected
    assert [t.position for t in sorted(stage(project, "To Do").tasks, key=lambda t: t.position)] == [0, 1, 2, 3, 4]


def test_moves_follow_the_filtered_board_and_stop_at_its_ends(logged_in, project, owner, column):
    """With a filter the buttons pass the next card shown; at either end of the shown column they change
    nothing, and their buttons are off."""
    for title in "AD":
        task_service.update_task(owner, column[title], title, "", "high", None)
    a, d = column["A"], column["D"]
    page = logged_in.get(f"/projects/{project.id}?priority=high&task={d.id}").get_data(as_text=True)
    assert re.findall(r'value="(\w+)"\s+aria-label="[^"]*" disabled', page) == ["down", "bottom"]
    logged_in.post(f"/tasks/{d.id}/reorder?priority=high", data={"move": "up"})
    assert order(project) == "DABXC"                     # past A, the card above it on the filtered board
    logged_in.post(f"/tasks/{d.id}/reorder?priority=high", data={"move": "up"})
    assert order(project) == "DABXC"
    page = logged_in.get(f"/projects/{project.id}?priority=high&task={a.id}").get_data(as_text=True)
    assert re.findall(r'value="(\w+)"\s+aria-label="[^"]*" disabled', page) == ["down", "bottom"]


def test_reordering_is_refused_to_viewers_and_for_unknown_moves(browser, team, column):
    project, viewer, member = team["project"], browser(), browser()
    login(viewer, team["viewer"].email)
    login(member, team["member"].email)
    c = column["C"]
    assert 'form="task-order-form"' not in viewer.get(f"/projects/{project.id}?task={c.id}").get_data(as_text=True)
    response = viewer.post(f"/tasks/{c.id}/reorder", data={"move": "top"}, headers={"Accept": "application/json"})
    assert response.status_code == 403
    response = member.post(f"/tasks/{c.id}/reorder", data={"move": "sideways"},
                           headers={"Accept": "application/json"})
    assert response.status_code == 400 and "top, up, down or to the bottom" in response.get_json()["error"]
    assert order(project) == "ABXCD"
