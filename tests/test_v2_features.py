"""Release 2.0 (SRS v2.0, Group E) through the services and through the pages' forms: FR-23 task estimates,
FR-24 duplicating a task, FR-25 editing one's own comments, FR-26 notification preferences and FR-27 sorting the
board (the Strategy pattern of services/board_sorting.py)."""
import ast
import csv
import io
import re
from datetime import date, datetime
from pathlib import Path

import pytest
from sqlalchemy import inspect, text

import repositories
from conftest import login
from extensions import db
from models import ESTIMATE_CHOICES, Role, Task
from services import activity_service, analytics_service, project_service, stage_service, task_service
from services.activity_service import NOTIFICATION_KINDS
from services.board_sorting import SORT_STRATEGIES, DueDateOrder, ManualOrder, SortStrategy, get_sort_strategy
from services.errors import NotFound, PermissionDenied, ServiceError, ValidationError
from services.permissions import READ_ONLY
from services.task_service import UNKNOWN_ESTIMATE, TaskFilter

SRC = Path(__file__).resolve().parents[1] / "src"


def stage(project, name):
    return next(s for s in project.stages if s.name == name)


def column(page: str, of_stage) -> str:
    """The markup of ``of_stage``'s column on a rendered board."""
    return re.search(rf'<section class="column[^"]*" data-stage-id="{of_stage.id}".*?</section>', page, re.S).group(0)


def titles(page: str, of_stage) -> list[str]:
    """The titles of the cards in ``of_stage``'s column, top to bottom."""
    return re.findall(r'<div class="task-title">([^<]+)</div>', column(page, of_stage))


def updates(project) -> list[str]:
    return [entry.summary for entry in sorted(project.activities, key=lambda entry: entry.id)
            if entry.action == "task.updated"]


def actions(project) -> list[str]:
    return [entry.action for entry in sorted(project.activities, key=lambda entry: entry.id)]


def kinds(user) -> list[str]:
    """The kinds of ``user``'s notifications, oldest first."""
    return [notification.kind for notification in sorted(user.notifications, key=lambda n: n.id)]


def accepted(action) -> bool:
    try:
        action()
    except ServiceError:
        return False
    return True


# ---------------------------------------------------------------- FR-23 estimates
def test_an_estimate_is_a_story_point_value_or_none_and_anything_else_is_refused(project, owner):
    sized = [task_service.create_task(owner, project, f"Sized {points}", estimate=points)
             for points in (*ESTIMATE_CHOICES, "13", "", None)]
    assert [task.estimate for task in sized] == [1, 2, 3, 5, 8, 13, 21, 13, None, None]
    task = sized[0]
    for wrong in (0, 4, 22, -1, "4", "0", "5.0", " 5", "five", "1e1"):
        with pytest.raises(ValidationError, match=re.escape(UNKNOWN_ESTIMATE)):
            task_service.create_task(owner, project, "Wrongly sized", estimate=wrong)
        with pytest.raises(ValidationError, match=re.escape(UNKNOWN_ESTIMATE)):
            task_service.update_task(owner, task, "Renamed", "", "high", None, estimate=wrong)
    assert len(project.tasks) == len(sized) and (task.title, task.priority, task.estimate) == ("Sized 1", "medium", 1)


def test_the_log_lists_the_estimate_among_the_changed_fields_only_when_it_changes(project, owner):
    task = task_service.create_task(owner, project, "Sized", estimate="3")
    task_service.update_task(owner, task, "Sized", "", "medium", None, estimate="8")
    task_service.update_task(owner, task, "Sized", "", "high", None)                 # no estimate given: kept
    task_service.update_task(owner, task, "Sized", "", "high", None, estimate="")    # "No estimate": removed
    task_service.update_task(owner, task, "Sized", "", "high", None, estimate="")    # nothing changed
    task_service.update_task(owner, task, "Sized", "", "high", None, estimate=1)
    assert updates(project) == ["updated WEB-1: estimate → 8 pts", "updated WEB-1: priority → high",
                                "updated WEB-1: estimate → none", "updated WEB-1: estimate → 1 pt"]
    assert task.estimate == 1


def _column_points(page: str, of_stage) -> tuple[str, bool, str]:
    """A column header's story points: their number, whether they are hidden, and their text."""
    found = re.search(r'<span class="column-points" data-points="(\d+)"([^>]*)>([^<]*)</span>', column(page, of_stage))
    return found.group(1), "hidden" in found.group(2), found.group(3)


def test_cards_show_their_estimate_and_each_column_the_points_of_its_active_tasks(logged_in, project, owner):
    todo, doing, done = (stage(project, name) for name in ("To Do", "In Progress", "Done"))
    task_service.create_task(owner, project, "Five", todo.id, estimate=5)
    task_service.create_task(owner, project, "Eight", todo.id, priority="high", estimate=8)
    task_service.create_task(owner, project, "Unsized", todo.id)
    shelved = task_service.create_task(owner, project, "Shelved", todo.id, estimate=21)
    task_service.set_archived(owner, shelved, True)                   # archived tasks add nothing
    task_service.create_task(owner, project, "One", doing.id, estimate=1)
    page = logged_in.get(f"/projects/{project.id}").get_data(as_text=True)
    assert _column_points(page, todo) == ("13", False, "13 pts")
    assert _column_points(page, doing) == ("1", False, "1 pt")
    assert _column_points(page, done) == ("0", True, "0 pts")         # shown only above zero
    cards = column(page, todo)
    assert cards.count('<span class="meta points" title="Estimate">') == 2 and ">5 pts</span>" in cards
    filtered = logged_in.get(f"/projects/{project.id}?priority=high").get_data(as_text=True)
    assert titles(filtered, todo) == ["Eight"] and _column_points(filtered, todo)[0] == "13"  # like the counter


def test_insights_and_the_csv_export_show_the_story_points(logged_in, project, owner):
    todo, done = stage(project, "To Do"), stage(project, "Done")
    task_service.create_task(owner, project, "Open", todo.id, estimate=8)
    task_service.create_task(owner, project, "Finished", done.id, estimate=3)
    task_service.create_task(owner, project, "Unsized", todo.id)
    shelved = task_service.create_task(owner, project, "Shelved", todo.id, estimate=13)
    task_service.set_archived(owner, shelved, True)                   # Insights leave archived tasks out
    assert analytics_service.project_stats(project)["points"] == {"total": 11, "done": 3, "remaining": 8}
    insights = logged_in.get(f"/projects/{project.id}/insights").get_data(as_text=True)
    stats = dict(re.findall(r'<div class="k">([^<]+)</div><div class="v">(\d+)</div>', insights))
    assert (stats["Total story points"], stats["Completed points"], stats["Remaining points"]) == ("11", "3", "8")

    response = logged_in.get(f"/projects/{project.id}/export.csv")
    rows = list(csv.reader(io.StringIO(response.data.decode("utf-8-sig"))))
    assert rows[0][9:] == ["Archived", "Estimate"]                          # the last column (FR-21)
    assert {row[1]: (row[9], row[10]) for row in rows[1:]} == {
        "Open": ("no", "8"), "Finished": ("no", "3"), "Unsized": ("no", ""), "Shelved": ("yes", "13")}


def test_the_json_api_includes_the_estimate(logged_in, project, owner):
    sized = task_service.create_task(owner, project, "Sized", estimate=13)
    unsized = task_service.create_task(owner, project, "Unsized")
    assert logged_in.get(f"/api/tasks/{sized.id}").get_json()["estimate"] == 13
    assert logged_in.get(f"/api/tasks/{unsized.id}").get_json()["estimate"] is None
    moved = logged_in.post(f"/api/tasks/{sized.id}/move", json={"stage_id": stage(project, "Done").id, "position": 0})
    assert moved.status_code == 200 and moved.get_json()["task"]["estimate"] == 13


def test_the_add_task_form_and_the_task_panel_set_change_and_remove_the_estimate(logged_in, project, owner):
    form = logged_in.get(f"/projects/{project.id}/tasks/new").get_data(as_text=True)
    options = re.search(r'<select class="select" id="estimate" name="estimate">(.*?)</select>', form, re.S).group(1)
    assert re.findall(r'<option value="(\d*)"', options) == ["", "1", "2", "3", "5", "8", "13", "21"]
    assert ">No estimate</option>" in options and ">1 pt</option>" in options and ">21 pts</option>" in options
    typed = {"title": "Sized", "priority": "medium"}
    refused = logged_in.post(f"/projects/{project.id}/tasks/new", data={**typed, "estimate": "7"})
    assert refused.status_code == 400 and UNKNOWN_ESTIMATE in refused.get_data(as_text=True)
    assert 'value="Sized"' in refused.get_data(as_text=True) and project.tasks == []
    created = logged_in.post(f"/projects/{project.id}/tasks/new", data={**typed, "estimate": "8"})
    task = next(t for t in project.tasks if t.title == "Sized")
    assert created.status_code == 302 and task.estimate == 8

    panel = logged_in.get(f"/projects/{project.id}?task={task.id}").get_data(as_text=True)
    assert '<option value="8" selected>8 pts</option>' in panel

    def save(estimate):
        return logged_in.post(f"/tasks/{task.id}", data={"title": "Sized", "priority": "medium",
                                                          "version": task.version, "estimate": estimate})
    assert save("13").status_code == 302 and task.estimate == 13
    refused = save("4")
    assert refused.status_code == 400 and UNKNOWN_ESTIMATE in refused.get_data(as_text=True)
    assert task.estimate == 13
    assert save("").status_code == 302 and task.estimate is None
    assert updates(project) == ["updated WEB-1: estimate → 13 pts", "updated WEB-1: estimate → none"]


def test_a_refused_task_form_keeps_the_estimate_that_was_chosen(browser, team):
    """A full stage refuses the "Add task" form, which keeps the chosen estimate; a save refused because a
    teammate changed the task meanwhile lists the estimate among the unsaved values."""
    project, owner, member = team["project"], team["owner"], team["member"]
    doing = stage(project, "In Progress")
    stage_service.update_stage(owner, project, doing.id, doing.name, 1)
    task = task_service.create_task(owner, project, "Fills the column", doing.id, estimate=2)
    mia = browser()
    login(mia, member.email)
    refused = mia.post(f"/projects/{project.id}/tasks/new", data={"title": "More", "stage_id": doing.id,
                                                                  "priority": "medium", "estimate": "8"})
    assert refused.status_code == 400 and '<option value="8" selected>8 pts</option>' in refused.get_data(as_text=True)
    opened = task.version
    task_service.update_task(owner, task, task.title, "", "urgent", None)          # a teammate's change
    stale = mia.post(f"/tasks/{task.id}", data={"title": task.title, "priority": "medium", "estimate": "13",
                                                 "version": opened})
    notice = re.search(r'<div class="draft-notice".*?</dl>', stale.get_data(as_text=True), re.S).group(0)
    assert stale.status_code == 409 and "<dt>Estimate</dt><dd>13 pts</dd>" in notice


def test_create_schema_gives_the_tasks_of_a_version_1_database_their_estimate_column(logged_in, project, owner):
    """SRS 2.6: the start-up schema step upgrades a version 1.0 database in place. Its tasks keep their data and
    have no estimate until one is chosen."""
    todo = stage(project, "To Do")
    with db.engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE tasks DROP COLUMN estimate")   # the tasks table of version 1.0
        connection.execute(text(
            "INSERT INTO tasks (project_id, stage_id, number, title, priority, position, is_archived, created_by_id, "
            "updated_at, created_at) VALUES (:project, :stage, 1, 'Written by version 1', 'high', 0, :archived, "
            ":owner, :written, :written)"),
            {"project": project.id, "stage": todo.id, "owner": owner.id, "archived": False,
             "written": datetime(2026, 6, 1, 9, 0)})
    repositories.create_schema()
    assert "estimate" in {column_info["name"] for column_info in inspect(db.engine).get_columns("tasks")}
    db.session.expire_all()
    task = project.tasks[0]
    assert (task.title, task.priority, task.estimate) == ("Written by version 1", "high", None)
    assert titles(logged_in.get(f"/projects/{project.id}").get_data(as_text=True), todo) == ["Written by version 1"]
    task_service.update_task(owner, task, task.title, "", "high", None, estimate="5")
    assert task.estimate == 5


# ---------------------------------------------------------------- FR-24 duplicating a task
def test_a_copy_takes_the_details_of_the_task_but_not_its_comments_or_history(team):
    project, owner, admin, member = team["project"], team["owner"], team["admin"], team["member"]
    doing = stage(project, "In Progress")
    bug = next(label for label in project.labels if label.name == "Bug")
    original = task_service.create_task(owner, project, "Fix login", doing.id, "Steps to reproduce", "urgent",
                                        "2030-01-15", [admin.id, member.id], [bug.id], estimate=5)
    first, gone, _last = (task_service.add_subtask(owner, original, title) for title in ("Reproduce", "Gone", "Fix"))
    task_service.toggle_subtask(owner, original, first.id)
    task_service.delete_subtask(owner, original, gone.id)            # the remaining items keep positions 0 and 2
    task_service.add_comment(admin, original, "On it")
    task_service.create_task(owner, project, "Next in line", doing.id)

    copy = task_service.duplicate_task(member, original)
    assert (copy.code, copy.title, copy.description, copy.priority, copy.due_date, copy.estimate) == (
        "WEB-3", "Copy of Fix login", "Steps to reproduce", "urgent", date(2030, 1, 15), 5)
    assert (copy.stage, copy.position, copy.is_archived, copy.created_by) == (doing, 2, False, member)
    assert set(copy.assignees) == {admin, member} and copy.labels == [bug]
    assert [(item.title, item.is_done, item.position) for item in copy.subtasks] == [
        ("Reproduce", False, 0), ("Fix", False, 1)]
    assert copy.comments == [] and [(item.title, item.is_done) for item in original.subtasks] == [
        ("Reproduce", True), ("Fix", False)]
    assert [(entry.action, entry.summary) for entry in project.activities
            if (entry.entity_type, entry.entity_id) == ("task", copy.id)] == [
        ("task.duplicated", "duplicated WEB-1 as WEB-3")]
    assert [n.kind for n in admin.notifications if n.task == copy] == ["assigned"]
    assert [n.kind for n in member.notifications if n.task == copy] == []      # not about one's own action


def test_the_copy_gets_a_new_code_and_a_title_cut_to_140_characters(project, owner):
    original = task_service.create_task(owner, project, "x" * 131 + " tail")
    task_service.delete_task(owner, task_service.create_task(owner, project, "Deleted"))    # WEB-2 is never reused
    copy = task_service.duplicate_task(owner, original)
    assert (copy.code, copy.title) == ("WEB-3", "Copy of " + "x" * 131)      # cut, without the space before "tail"
    longest = task_service.duplicate_task(owner, task_service.create_task(owner, project, "y" * 140))
    assert longest.title == "Copy of " + "y" * 132 and len(longest.title) == 140
    done = stage(project, "Done")
    finished = task_service.duplicate_task(owner, task_service.create_task(owner, project, "Finished", done.id))
    assert finished.stage == done and finished.completed_at is not None       # a copy in Done is done too


def test_duplicating_is_refused_at_the_wip_limit_to_viewers_and_in_archived_projects(team):
    project, owner = team["project"], team["owner"]
    doing = stage(project, "In Progress")
    stage_service.update_stage(owner, project, doing.id, doing.name, 1)
    full = task_service.create_task(owner, project, "Fills the column", doing.id)
    with pytest.raises(ValidationError, match="“In Progress” has reached its WIP limit of 1"):
        task_service.duplicate_task(owner, full)
    task_service.set_archived(owner, full, True)              # an archived task takes no slot, but its copy does
    copy = task_service.duplicate_task(owner, full)
    assert not copy.is_archived and copy.stage == doing
    with pytest.raises(ValidationError, match="WIP limit"):
        task_service.duplicate_task(owner, copy)
    free = task_service.create_task(owner, project, "Free")
    with pytest.raises(PermissionDenied):
        task_service.duplicate_task(team["viewer"], free)
    project_service.set_archived(owner, project, True)
    with pytest.raises(ValidationError, match=re.escape(READ_ONLY)):
        task_service.duplicate_task(owner, free)
    assert len(project.tasks) == 3 and project.task_counter == 3             # the refusals created nothing


def test_the_duplicate_button_opens_the_copy_on_the_board_as_it_was(logged_in, project, owner):
    task = task_service.create_task(owner, project, "Release notes", priority="high")
    panel = logged_in.get(f"/projects/{project.id}?priority=high&sort=due&task={task.id}").get_data(as_text=True)
    assert (f'<form method="post" action="/tasks/{task.id}/duplicate?priority=high&amp;sort=due" '
            'class="inline-form">') in panel
    response = logged_in.post(f"/tasks/{task.id}/duplicate?priority=high&sort=due")
    copy = next(t for t in project.tasks if t.title == "Copy of Release notes")
    assert response.status_code == 302
    assert response.headers["Location"] == f"/projects/{project.id}?priority=high&sort=due&task={copy.id}"
    board = logged_in.get(response.headers["Location"]).get_data(as_text=True)
    assert "<span>Duplicated as WEB-2.</span>" in board
    assert 'id="task-title" name="title" value="Copy of Release notes"' in board          # the copy's panel


def test_the_duplicate_button_is_offered_exactly_when_the_server_accepts_it(browser, team):
    project, owner = team["project"], team["owner"]
    doing = stage(project, "In Progress")
    task = task_service.create_task(owner, project, "Card", doing.id)
    member, viewer = browser(), browser()
    login(member, team["member"].email)
    login(viewer, team["viewer"].email)
    panel = f"/projects/{project.id}?task={task.id}"
    button = f'action="/tasks/{task.id}/duplicate"'
    assert button in member.get(panel).get_data(as_text=True) and button not in viewer.get(panel).get_data(as_text=True)
    assert viewer.post(f"/tasks/{task.id}/duplicate", headers={"Accept": "application/json"}).status_code == 403

    stage_service.update_stage(owner, project, doing.id, doing.name, 1)        # the stage is full now
    page = member.get(panel).get_data(as_text=True)
    assert '<button class="btn sm" type="submit" disabled aria-describedby="duplicate-note">' in page
    assert '<span class="small faint" id="duplicate-note">“In Progress” has reached its WIP limit.</span>' in page
    refused = member.post(f"/tasks/{task.id}/duplicate", headers={"Referer": f"http://localhost{panel}"},
                          follow_redirects=True)
    assert "“In Progress” has reached its WIP limit of 1" in refused.get_data(as_text=True)

    stage_service.update_stage(owner, project, doing.id, doing.name, "")
    project_service.set_archived(owner, project, True)
    assert button not in member.get(panel).get_data(as_text=True)
    db.session.expire_all()
    assert [t.title for t in project.tasks] == ["Card"]


# ---------------------------------------------------------------- FR-25 editing one's own comments
def test_the_author_edits_a_comment_with_the_rules_of_a_new_one_and_the_edit_is_logged(team):
    project, owner, member = team["project"], team["owner"], team["member"]
    task = task_service.create_task(owner, project, "Discussed")
    comment = task_service.add_comment(member, task, "Frist draft")
    assert comment.edited_at is None
    edited = task_service.edit_comment(member, task, comment.id, " First draft\r\nwith a second line ")
    assert edited is comment and comment.body == "First draft\nwith a second line" and comment.edited_at is not None
    assert [(entry.action, entry.summary, entry.actor) for entry in sorted(project.activities, key=lambda e: e.id)
            if entry.action.startswith("comment.")] == [("comment.created", "commented on WEB-1", member),
                                                          ("comment.edited", "edited a comment on WEB-1", member)]
    for refused in ("", " \r\n ", "x" * 2001):                                   # as for a new comment (FR-16)
        with pytest.raises(ValidationError, match="between 1 and 2000"):
            task_service.edit_comment(member, task, comment.id, refused)
    with pytest.raises(PermissionDenied, match="You can only edit your own comments."):
        task_service.edit_comment(owner, task, comment.id, "Corrected by the owner")
    elsewhere = task_service.create_task(owner, project, "Elsewhere")
    with pytest.raises(NotFound, match="Comment not found."):
        task_service.edit_comment(member, elsewhere, comment.id, "Moved")
    assert comment.body == "First draft\nwith a second line"
    task_service.delete_comment(owner, task, comment.id)                         # the owner may still delete it
    assert task.comments == []


def test_saving_a_comment_unchanged_changes_nothing(team):
    """UC-25 3a: no log entry, and the edit time stays as it was, also for the text exactly as a browser sends it."""
    project, owner = team["project"], team["owner"]
    task = task_service.create_task(owner, project, "Discussed")
    comment = task_service.add_comment(owner, task, "Line one")
    task_service.edit_comment(owner, task, comment.id, "Line one\nLine two")
    edited_at, updated_at, logged = comment.edited_at, task.updated_at, len(project.activities)
    task_service.edit_comment(owner, task, comment.id, "Line one\r\nLine two  ")
    assert (comment.body, comment.edited_at, task.updated_at, len(project.activities)) == (
        "Line one\nLine two", edited_at, updated_at, logged)
    untouched = task_service.add_comment(owner, task, "Never edited")
    task_service.edit_comment(owner, task, untouched.id, "Never edited")
    assert untouched.edited_at is None and actions(project)[-1] == "comment.created"


def test_the_edit_control_is_offered_exactly_when_the_server_accepts_the_edit(team):
    """can_edit_comment, which decides the panel's Edit control, agrees with edit_comment for every role, author
    and archived state: nobody but the author edits, not even an admin, and only while a Member or higher of a
    project that is not archived."""
    project, owner, member = team["project"], team["owner"], team["member"]
    task = task_service.create_task(owner, project, "Discussed")
    for archived in (False, True):
        for author_role in ("owner", "admin", "member"):
            for actor_role in ("owner", "admin", "member", "viewer"):
                project_service.set_archived(owner, project, False)
                comment = task_service.add_comment(team[author_role], task, f"By the {author_role}")
                project_service.set_archived(owner, project, archived)
                offered = task_service.can_edit_comment(team[actor_role], comment)
                assert offered is accepted(lambda: task_service.edit_comment(team[actor_role], task, comment.id, "New"))
                assert offered is (not archived and actor_role == author_role), (actor_role, author_role, archived)
    project_service.set_archived(owner, project, False)
    written = task_service.add_comment(member, task, "Written as a member")
    project_service.change_role(owner, project, member.id, Role.VIEWER)            # viewers do not comment
    assert not task_service.can_edit_comment(member, written)
    with pytest.raises(PermissionDenied):
        task_service.edit_comment(member, task, written.id, "Written as a viewer")


def test_an_edit_notifies_only_the_members_it_mentions_for_the_first_time(team, make_user):
    """Mia was mentioned before, Olivia is the author, Zoe is no member, and Adam, an assignee, heard of the comment
    already: of the five, only Victor, newly mentioned, gets a notification."""
    project, owner, admin, member, viewer = (team[key] for key in ("project", "owner", "admin", "member", "viewer"))
    outsider = make_user("Zoe Outsider", "zoe@lanes.test")
    task = task_service.create_task(owner, project, "Discussed", assignee_ids=[admin.id])
    comment = task_service.add_comment(owner, task, "Thoughts, @mia?")
    people = (owner, admin, member, viewer, outsider)

    def notified(user) -> list[tuple[str, str]]:
        return [(n.kind, n.message) for n in sorted(user.notifications, key=lambda n: n.id)]
    before = {user.first_name: len(notified(user)) for user in people}
    task_service.edit_comment(owner, task, comment.id, "Thoughts, @mia? And @victor, @olivia and @zoe?")
    assert {user.first_name: notified(user)[before[user.first_name]:] for user in people} == {
        "Olivia": [], "Adam": [], "Mia": [], "Zoe": [],
        "Victor": [("mentioned", "Olivia Owner mentioned you on WEB-1")]}


def test_the_edit_form_works_without_javascript_and_comes_back_to_the_comment(browser, team):
    project, owner, member = team["project"], team["owner"], team["member"]
    task = task_service.create_task(owner, project, "Discussed", priority="high")
    mine = task_service.add_comment(member, task, "Frist <b>draft</b>")
    theirs = task_service.add_comment(owner, task, "The owner's note")
    mia, olivia = browser(), browser()
    login(mia, member.email)
    login(olivia, owner.email)
    panel = f"/projects/{project.id}?priority=high&sort=due&task={task.id}"
    page = mia.get(panel).get_data(as_text=True)
    assert (f'<form method="post" action="/tasks/{task.id}/comments/{mine.id}/edit?priority=high&amp;sort=due" '
            'class="stack-sm">') in page and f"/comments/{theirs.id}/edit" not in page
    assert 'aria-label="Comment text">Frist &lt;b&gt;draft&lt;/b&gt;</textarea>' in page          # escaped (NFR-02)
    assert (f'href="/projects/{project.id}?task={task.id}&amp;priority=high&amp;sort=due" '
            'data-cancel-edit>Cancel</a>') in page                        # a page load without JavaScript
    as_owner = olivia.get(panel).get_data(as_text=True)                   # who may delete Mia's comment, not edit it
    assert f"/comments/{mine.id}/delete" in as_owner and f"/comments/{mine.id}/edit" not in as_owner
    assert f"/comments/{theirs.id}/edit" in as_owner

    saved = mia.post(f"/tasks/{task.id}/comments/{mine.id}/edit?priority=high&sort=due", data={"body": "First draft"})
    assert saved.status_code == 302 and saved.headers["Location"] == (
        f"/projects/{project.id}?priority=high&sort=due&task={task.id}#comment-{mine.id}")
    page = mia.get(saved.headers["Location"]).get_data(as_text=True)
    shown = re.search(rf'<div class="comment" id="comment-{mine.id}" tabindex="-1">(.*?)'
                      r'<div class="comment-body">([^<]*)</div>', page, re.S)
    assert '· <span title="Edited just now">edited</span>' in shown.group(1) and shown.group(2) == "First draft"
    assert "edited</span>" not in re.search(rf'id="comment-{theirs.id}".*?</div>', page, re.S).group(0)
    refused = olivia.post(f"/tasks/{task.id}/comments/{mine.id}/edit", data={"body": "Hijacked"},
                          headers={"Accept": "application/json"})
    assert refused.status_code == 403 and refused.get_json() == {"error": "You can only edit your own comments."}
    empty = mia.post(f"/tasks/{task.id}/comments/{mine.id}/edit", data={"body": " "},
                     headers={"Referer": f"http://localhost{panel}"}, follow_redirects=True)
    assert "Comment must be between 1 and 2000 characters." in empty.get_data(as_text=True)
    db.session.expire_all()
    assert mine.body == "First draft"


def test_create_schema_gives_the_comments_and_users_of_a_version_1_database_their_new_columns(logged_in, project,
                                                                                               owner):
    """SRS 2.6: the start-up schema step upgrades a version 1.0 database in place. Its comments count as never
    edited and its users mute nothing, until they edit or choose otherwise."""
    task = task_service.create_task(owner, project, "Discussed")
    comment = task_service.add_comment(owner, task, "Written by version 1")
    with db.engine.begin() as connection:                       # the comments and users tables of version 1.0
        connection.exec_driver_sql("ALTER TABLE comments DROP COLUMN edited_at")
        connection.exec_driver_sql("ALTER TABLE users DROP COLUMN muted_notifications")
    repositories.create_schema()
    columns = {table: {column["name"] for column in inspect(db.engine).get_columns(table)}
               for table in ("comments", "users")}
    assert "edited_at" in columns["comments"] and "muted_notifications" in columns["users"]
    db.session.expire_all()
    assert (comment.body, comment.edited_at, owner.muted_notifications) == ("Written by version 1", None, None)
    panel = logged_in.get(f"/projects/{project.id}?task={task.id}").get_data(as_text=True)
    assert "Written by version 1" in panel and "edited</span>" not in panel
    task_service.edit_comment(owner, task, comment.id, "Edited in version 2")
    activity_service.set_notification_preferences(owner, ["assigned"])
    assert comment.edited_at is not None and owner.wants_notification("assigned")
    assert not owner.wants_notification("mentioned")


# ---------------------------------------------------------------- FR-26 notification preferences
@pytest.mark.parametrize("muted", list(NOTIFICATION_KINDS))
def test_a_muted_kind_of_notification_is_never_created_and_the_log_stays_complete(team, make_user, muted):
    """Nia, who muted one kind, gets every notification but that one, due-date reminders included; the activity
    log still records every change, and Mia, who muted nothing, gets all of hers."""
    project, owner, member = team["project"], team["owner"], team["member"]
    nia = make_user("Nia Newcomer", "nia@lanes.test")
    activity_service.set_notification_preferences(nia, [kind for kind in NOTIFICATION_KINDS if kind != muted])
    assert nia.muted_notifications == [muted]
    logged = len(project.activities)
    project_service.add_member(owner, project, nia.email, Role.MEMBER)                       # invited
    task = task_service.create_task(owner, project, "Due today", due_date=date.today().isoformat(),
                                    assignee_ids=[nia.id, member.id])                         # assigned
    task_service.add_comment(owner, task, "Any news?")                                        # commented
    task_service.add_comment(owner, task, "@nia over to you")                                 # mentioned
    activity_service.generate_due_reminders(nia)                                              # due soon
    assert kinds(nia) == [kind for kind in ("invited", "assigned", "commented", "mentioned", "due_soon")
                          if kind != muted]
    assert kinds(member)[-3:] == ["assigned", "commented", "commented"]
    assert actions(project)[logged:] == ["member.added", "task.created", "comment.created", "comment.created"]


def test_the_profile_page_saves_the_kinds_left_ticked_and_no_unknown_kind(logged_in, owner):
    """UC-26: Profile shows the five kinds, all on for a new account; saving keeps the ticked ones and mutes the
    others. An unknown kind is not saved (E1), and every kind on again restores the default (2a)."""
    def boxes(page: str) -> list[tuple[str, bool, str]]:
        form = re.search(r'<form method="post" action="/profile/notifications".*?</form>', page, re.S).group(0)
        return [(kind, checked == "checked", label) for kind, checked, label in re.findall(
            r'<input type="checkbox" name="receive" value="(\w+)" ?(checked)?> ([^<]+)</label>', form)]

    labels = ["I am added to a project", "A task is assigned to me", "Someone @mentions me",
              "New comment on a task assigned to me", "A task assigned to me is due soon or overdue"]
    assert boxes(logged_in.get("/profile").get_data(as_text=True)) == [
        (kind, True, label) for kind, label in zip(NOTIFICATION_KINDS, labels)]
    saved = logged_in.post("/profile/notifications", data={"receive": ["mentioned", "assigned", "everything"]})
    assert saved.status_code == 302 and saved.headers["Location"] == "/profile#notifications"
    assert owner.muted_notifications == ["invited", "commented", "due_soon"]
    page = logged_in.get("/profile").get_data(as_text=True)
    assert "Notification settings saved." in page
    assert [checked for _kind, checked, _label in boxes(page)] == [False, True, True, False, False]
    logged_in.post("/profile/notifications", data={"receive": list(NOTIFICATION_KINDS)})
    stored = db.session.scalar(text("SELECT muted_notifications IS NULL FROM users WHERE id = :id"), {"id": owner.id})
    assert owner.muted_notifications is None and stored                          # SQL NULL, as for a new account
    logged_in.post("/profile/notifications")                                     # every box cleared
    assert owner.muted_notifications == list(NOTIFICATION_KINDS)


def test_while_reminders_are_muted_opening_home_creates_none(browser, team):
    """FR-14 with FR-26: once Mia switches the reminders on again, her next visit to Home reminds her, once."""
    project, owner, member = team["project"], team["owner"], team["member"]
    task_service.create_task(owner, project, "Due today", due_date=date.today().isoformat(), assignee_ids=[member.id])
    mia = browser()
    login(mia, member.email)

    def reminders() -> int:
        return [n.kind for n in activity_service.notifications_for(member)].count("due_soon")
    mia.post("/profile/notifications", data={"receive": [kind for kind in NOTIFICATION_KINDS if kind != "due_soon"]})
    assert mia.get("/home").status_code == 200 and reminders() == 0
    mia.post("/profile/notifications", data={"receive": list(NOTIFICATION_KINDS)})
    mia.get("/home")
    mia.get("/home")
    assert reminders() == 1


def _calls(function: ast.FunctionDef) -> set[str]:
    """The names of the functions and classes that ``function`` calls."""
    return {node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
            for node in ast.walk(function) if isinstance(node, ast.Call)}


def test_every_notification_is_created_in_the_one_place_that_skips_muted_kinds():
    """FR-26 is enforced in one place: activity_service._notify is the only code that builds a Notification or adds
    a due-date reminder, so no feature can create a notification past the user's preferences."""
    creators = {f"{path.relative_to(SRC).as_posix()}:{function.name}"
                for path in SRC.rglob("*.py")
                for function in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
                if isinstance(function, ast.FunctionDef) and _calls(function) & {"Notification", "add_due_reminder"}}
    assert creators == {"services/activity_service.py:_notify"}


# ---------------------------------------------------------------- FR-27 sorting the board
def _cards() -> list[Task]:
    """The cards A to G of one column (in manual order), as a list in none of the orders.

    Of two cards that an order's first keys tie, the list holds first the one that its last key puts second (G
    before C, both urgent and due Dec 10; B before D and A before G, each pair updated at the same moment), so an
    order that leaves out that key gets them the wrong way round.
    """
    rows = [("A", "low", None, datetime(2026, 12, 1)), ("B", "urgent", date(2026, 12, 20), datetime(2026, 12, 4)),
            ("C", "urgent", date(2026, 12, 10), datetime(2026, 12, 2)), ("D", "high", None, datetime(2026, 12, 4)),
            ("E", "urgent", None, datetime(2026, 12, 3)),
            ("F", "medium", date(2026, 12, 10), datetime(2026, 11, 30)),
            ("G", "urgent", date(2026, 12, 10), datetime(2026, 12, 1))]
    cards = [Task(id=place + 1, position=place, title=title, priority=priority, due_date=due, updated_at=updated)
             for place, (title, priority, due, updated) in enumerate(rows)]
    return [cards[place] for place in (5, 1, 3, 0, 6, 4, 2)]


@pytest.mark.parametrize("key, expected", [
    ("manual", "ABCDEFG"),
    ("priority", "CGBEDFA"),    # urgent (Dec 10, Dec 10, Dec 20, none), high, medium, low; ties in manual order
    ("due", "CGFBEDA"),         # Dec 10 (urgent, urgent, medium), Dec 20, then no date by priority
    ("updated", "DBECGAF"),     # newest first; of two updated at the same moment the newer task first
])
def test_each_order_sorts_a_column_as_the_srs_describes_it(key, expected):
    cards = _cards()
    ordered = SORT_STRATEGIES[key].sort(cards)
    assert "".join(task.title for task in ordered) == expected
    assert [task.title for task in cards] == list("FBDAGEC")                    # a new list, the input unchanged


def test_four_orders_are_registered_and_an_unknown_one_falls_back_to_manual_order():
    assert [(order.key, order.label, order.allows_reorder) for order in SORT_STRATEGIES.values()] == [
        ("manual", "Manual order", True), ("priority", "Priority", False), ("due", "Due date", False),
        ("updated", "Recently updated", False)]
    assert all(isinstance(order, SortStrategy) for order in SORT_STRATEGIES.values())
    with pytest.raises(TypeError):
        SortStrategy()                                                          # abstract: sort() is missing
    assert isinstance(get_sort_strategy("due"), DueDateOrder)
    for unknown in (None, "", "sideways", "PRIORITY", "Manual"):
        assert isinstance(get_sort_strategy(unknown), ManualOrder)
        assert TaskFilter({"sort": unknown}).sort.key == "manual"


def test_the_order_travels_in_the_url_with_the_filters_and_is_no_filter_itself():
    assert TaskFilter({"sort": "priority", "priority": "high"}).as_args() == {"priority": "high", "sort": "priority"}
    assert TaskFilter({"sort": "manual", "priority": "high"}).as_args() == {"priority": "high"}   # the default
    only_sorted = TaskFilter({"sort": "updated"})
    assert only_sorted.as_args() == {"sort": "updated"} and not only_sorted.active      # Search lists nothing


def test_the_board_sorts_every_column_by_the_chosen_strategy(project, owner):
    todo, doing = stage(project, "To Do"), stage(project, "In Progress")
    for title, stage_id, priority in (("Low", todo.id, "low"), ("Urgent", todo.id, "urgent"),
                                      ("High", todo.id, "high"), ("Medium", doing.id, "medium"),
                                      ("Also urgent", doing.id, "urgent")):
        task_service.create_task(owner, project, title, stage_id, priority=priority)

    def board(**args):
        grouped = task_service.board_tasks(project, TaskFilter(args, owner))
        return [[task.title for task in grouped[s.id]] for s in (todo, doing)]
    assert board() == [["Low", "Urgent", "High"], ["Medium", "Also urgent"]]
    assert board(sort="priority") == [["Urgent", "High", "Low"], ["Also urgent", "Medium"]]
    assert board(sort="priority", q="urgent") == [["Urgent"], ["Also urgent"]]          # with the filters


def test_a_new_order_is_one_more_strategy_and_no_service_changes(project, owner, monkeypatch):
    """NFR-05: board_tasks applies whatever strategy the filter chose."""
    class TitleOrder(SortStrategy):
        key = "title"
        label = "Title"

        def sort(self, tasks):
            return sorted(tasks, key=lambda task: task.title)

    monkeypatch.setitem(SORT_STRATEGIES, TitleOrder.key, TitleOrder())
    for title in ("Charlie", "Alpha", "Bravo"):
        task_service.create_task(owner, project, title)
    grouped = task_service.board_tasks(project, TaskFilter({"sort": "title"}))
    assert [task.title for task in grouped[stage(project, "To Do").id]] == ["Alpha", "Bravo", "Charlie"]


def test_a_sorted_board_has_no_draggable_cards_and_tells_those_who_could_drag_why(browser, team):
    project, owner = team["project"], team["owner"]
    todo = stage(project, "To Do")
    for title, priority in (("Low", "low"), ("Urgent", "urgent"), ("High", "high")):
        task_service.create_task(owner, project, title, todo.id, priority=priority)
    member, viewer = browser(), browser()
    login(member, team["member"].email)
    login(viewer, team["viewer"].email)
    board = f"/projects/{project.id}"
    hint = "Sorted by priority — switch to Manual order to drag cards."

    manual = member.get(board).get_data(as_text=True)
    assert titles(manual, todo) == ["Low", "Urgent", "High"] and manual.count('draggable="true"') == 3
    assert 'data-editable="1"' in manual and "switch to Manual order" not in manual
    assert '<option value="manual" selected>Manual order</option>' in manual

    page = member.get(f"{board}?sort=priority").get_data(as_text=True)
    assert titles(page, todo) == ["Urgent", "High", "Low"] and hint in page
    assert 'draggable="true"' not in page and 'data-editable="0"' in page
    assert '<option value="priority" selected>Priority</option>' in page
    cards = re.findall(r'<a class="task-card[^"]*" id="task-\d+"\s+href="([^"]+)"', page)
    assert len(cards) == 3 and all("sort=priority" in href for href in cards)         # opening a card keeps it
    assert f'<a class="btn ghost sm" href="{board}">' in page                         # Clear resets it

    as_viewer = viewer.get(f"{board}?sort=priority").get_data(as_text=True)
    assert titles(as_viewer, todo) == ["Urgent", "High", "Low"] and "switch to Manual order" not in as_viewer
    unknown = member.get(f"{board}?sort=sideways").get_data(as_text=True)
    assert titles(unknown, todo) == ["Low", "Urgent", "High"] and unknown.count('draggable="true"') == 3
    project_service.set_archived(owner, project, True)
    archived = member.get(f"{board}?sort=priority").get_data(as_text=True)
    assert "switch to Manual order" not in archived and 'draggable="true"' not in archived


def test_the_filter_bar_applies_the_order_without_javascript_and_panel_actions_keep_it(logged_in, project, owner):
    task = task_service.create_task(owner, project, "Card")
    task_service.create_task(owner, project, "Other")
    board = logged_in.get(f"/projects/{project.id}").get_data(as_text=True)
    filterbar = re.search(r'<form class="filterbar".*?</form>', board, re.S).group(0)
    assert '<label class="small muted" for="board-sort">Sort</label>' in filterbar
    assert '<select class="select sm" id="board-sort" name="sort" data-autosubmit>' in filterbar
    assert '<button class="btn sm" type="submit">Apply</button>' in filterbar and "Clear" not in filterbar

    sorted_panel = logged_in.get(f"/projects/{project.id}?sort=due&task={task.id}").get_data(as_text=True)
    assert 'id="task-order-form"' not in sorted_panel and 'form="task-order-form"' not in sorted_panel
    assert "Sorted by due date — switch to Manual order to reorder cards." in sorted_panel
    manual_panel = logged_in.get(f"/projects/{project.id}?task={task.id}").get_data(as_text=True)
    assert 'id="task-order-form"' in manual_panel and "switch to Manual order" not in manual_panel

    commented = logged_in.post(f"/tasks/{task.id}/comments?sort=due", data={"body": "Noted"})
    assert commented.headers["Location"] == f"/projects/{project.id}?sort=due&task={task.id}#comments"
    saved = logged_in.post(f"/tasks/{task.id}?sort=due", data={"title": "Card", "priority": "high",
                                                                "version": task.version})
    assert saved.headers["Location"] == f"/projects/{project.id}?sort=due&task={task.id}"
    created = logged_in.post(f"/projects/{project.id}/tasks?sort=due", data={"title": "Quick"})
    assert created.headers["Location"] == f"/projects/{project.id}?sort=due"


def test_cards_are_reordered_without_dragging_only_in_manual_order(logged_in, project, owner):
    """The panel's Top / Up / Down / Bottom pass the neighbouring card the board shows, which only the manual
    order shows in their places: like dragging, they need it (FR-12)."""
    first, second = (task_service.create_task(owner, project, title) for title in ("First", "Second"))
    with pytest.raises(ValidationError, match="switch the board to Manual order first"):
        task_service.reorder_task(owner, second, "top", TaskFilter({"sort": "due"}))
    refused = logged_in.post(f"/tasks/{second.id}/reorder?sort=priority", data={"move": "top"},
                             headers={"Accept": "application/json"})
    assert refused.status_code == 400 and refused.get_json() == {"error": task_service.REORDER_SORTED}
    assert (first.position, second.position) == (0, 1)
    moved = logged_in.post(f"/tasks/{second.id}/reorder", data={"move": "top"})
    assert moved.status_code == 302 and (first.position, second.position) == (1, 0)
