"""FR-10/11 Task CRUD, FR-13 Assignment, FR-14 Due dates, FR-15 Checklists,
FR-16 Comments & mentions, FR-18 Search/filter, FR-19 My Tasks."""
import re
from datetime import date, datetime, timedelta

import pytest

from extensions import db
from models import ActivityLog, Notification
from services import project_service, stage_service, task_service
from services.errors import Conflict, NotFound, PermissionDenied, ValidationError
from services.parsing import parse_id
from services.task_service import TaskFilter
from conftest import login


def test_create_task_numbers_and_defaults(project, owner):
    first = task_service.create_task(owner, project, "First")
    second = task_service.create_task(owner, project, "Second", priority="high")
    assert (first.code, second.code) == ("WEB-1", "WEB-2")
    assert first.stage.name == "To Do" and first.priority == "medium"
    assert second.position == 1


def test_task_validation(project, owner):
    with pytest.raises(ValidationError):
        task_service.create_task(owner, project, "   ")
    with pytest.raises(ValidationError):
        task_service.create_task(owner, project, "x" * 141)
    with pytest.raises(ValidationError):
        task_service.create_task(owner, project, "Bad date", due_date="13/10/2026")
    with pytest.raises(ValidationError):
        task_service.create_task(owner, project, "Bad priority", priority="critical")


def test_assign_only_members(team, make_user):
    project, owner, member = team["project"], team["owner"], team["member"]
    task = task_service.create_task(owner, project, "Assign", assignee_ids=[member.id])
    assert task.assignees == [member]
    with pytest.raises(ValidationError):
        task_service.update_task(owner, task, "Assign", "", "medium", None, [make_user().id])


def test_labels_only_of_the_task_s_own_project(project, owner):
    other = project_service.create_project(owner, "Other board", key="OTH")
    with pytest.raises(ValidationError, match="Unknown label for this project."):
        task_service.create_task(owner, project, "Labelled", label_ids=[other.labels[0].id])
    assert project.tasks == []


def test_update_task_and_notify_new_assignee(team):
    project, owner, member = team["project"], team["owner"], team["member"]
    task = task_service.create_task(owner, project, "Edit me")
    task_service.update_task(owner, task, "Edited", "Details", "urgent", "2030-01-01", [member.id], [])
    assert (task.title, task.priority, task.due_date) == ("Edited", "urgent", date(2030, 1, 1))
    assert [n.kind for n in member.notifications].count("assigned") == 1


def test_due_status(project, owner):
    today = date.today()
    overdue = task_service.create_task(owner, project, "Late", due_date=(today - timedelta(days=1)).isoformat())
    soon = task_service.create_task(owner, project, "Soon", due_date=today.isoformat())
    later = task_service.create_task(owner, project, "Later", due_date=(today + timedelta(days=10)).isoformat())
    none = task_service.create_task(owner, project, "No date")
    assert [t.due_status for t in (overdue, soon, later, none)] == ["overdue", "soon", "later", None]
    done = next(s for s in project.stages if s.is_done)
    task_service.move_task(owner, overdue, done.id, 0)
    assert overdue.due_status == "done"


def test_archive_restore_delete_permissions(team):
    project, owner, admin, member = team["project"], team["owner"], team["admin"], team["member"]
    mine = task_service.create_task(member, project, "Mine")
    theirs = task_service.create_task(owner, project, "Theirs")
    task_service.set_archived(member, mine, True)
    assert mine.is_archived
    task_service.set_archived(member, mine, False)
    with pytest.raises(PermissionDenied):
        task_service.delete_task(member, theirs)        # not the creator, not admin
    task_service.delete_task(member, mine)               # creator may delete
    task_service.delete_task(admin, theirs)              # admin may delete any
    assert project.tasks == []


def test_viewer_cannot_edit(team):
    task = task_service.create_task(team["owner"], team["project"], "Read only")
    with pytest.raises(PermissionDenied):
        task_service.update_task(team["viewer"], task, "Changed", "", "low", None)
    with pytest.raises(PermissionDenied):
        task_service.add_comment(team["viewer"], task, "hi")


def test_checklist_progress(project, owner):
    task = task_service.create_task(owner, project, "Checklist")
    items = [task_service.add_subtask(owner, task, name) for name in ("One", "Two")]
    task_service.toggle_subtask(owner, task, items[0].id)
    assert task.subtask_progress == (1, 2)
    task_service.delete_subtask(owner, task, items[1].id)
    assert task.subtask_progress == (1, 1)
    with pytest.raises(NotFound):
        task_service.toggle_subtask(owner, task, 9999)


def test_new_checklist_items_go_to_the_end_also_after_deletions(project, owner):
    """Regression: a new item took position len(checklist), which an older item still had after deletions,
    so it was shown in the middle of the list (c, e, d)."""
    task = task_service.create_task(owner, project, "Checklist")
    items = [task_service.add_subtask(owner, task, name) for name in "abcd"]
    for item in items[:2]:
        task_service.delete_subtask(owner, task, item.id)
    task_service.add_subtask(owner, task, "e")
    assert [s.title for s in task.subtasks] == ["c", "d", "e"]


def test_overlong_task_descriptions_are_refused_not_cut(project, owner):
    """Regression: a description over 5,000 characters was silently cut to its first 5,000."""
    task = task_service.create_task(owner, project, "Fits", description="x" * 5000)
    with pytest.raises(ValidationError, match="at most 5,000 characters"):
        task_service.create_task(owner, project, "Too long", description="y" * 5001)
    with pytest.raises(ValidationError, match="at most 5,000 characters"):
        task_service.update_task(owner, task, "Fits", "z" * 5001, "medium", None)
    assert task.description == "x" * 5000
    typed = ("w" * 99 + "\r\n") * 49 + "w" * 100    # 5,000 characters as the browser counts its line breaks
    task_service.update_task(owner, task, "Fits", typed, "medium", None)
    assert len(task.description) == 5000 and "\r" not in task.description


def test_a_task_form_opened_before_someone_elses_change_saves_nothing(team):
    """Regression: saving a task panel opened before a teammate's change silently undid it (moved the task
    back, cleared its completion and re-assigned people), and logged the undoing as the saver's edit."""
    project, owner, member = team["project"], team["owner"], team["member"]
    todo, done = (next(s for s in project.stages if s.name == name) for name in ("To Do", "Done"))
    task = task_service.create_task(owner, project, "Release notes", assignee_ids=[member.id])
    opened = task.version                                # the version the owner's form shows
    task_service.move_task(member, task, done.id)        # a teammate drags it to Done meanwhile
    logged = len(project.activities)
    with pytest.raises(Conflict, match="WEB-1 was changed by someone else while you were editing, so your edits "
                                       "were not saved."):
        task_service.update_task(owner, task, "Release notes", "My notes", "medium", None, [], [], todo.id,
                                 version=opened)
    assert (task.stage, task.description, task.assignees) == (done, "", [member])
    assert task.completed_at is not None and len(project.activities) == logged
    reloaded = task.version
    for _click in range(2):                              # the reloaded form saves; a double click saves it once
        task_service.update_task(owner, task, "Release notes", "My notes", "medium", None, [member.id], [], done.id,
                                 version=reloaded)
    assert (task.description, task.version, len(project.activities)) == ("My notes", reloaded + 1, logged + 1)


def test_the_task_version_counts_the_changes_that_the_task_form_shows(team):
    """Edits, assignees, labels, its own stage and archiving make an open form outdated; comments, checklist
    items and reordering within the column do not, since the form does not show them."""
    project, owner, member = team["project"], team["owner"], team["member"]
    todo, done = (next(s for s in project.stages if s.name == name) for name in ("To Do", "Done"))
    bug = next(lbl for lbl in project.labels if lbl.name == "Bug")
    task = task_service.create_task(owner, project, "Versioned")
    task_service.create_task(owner, project, "Neighbour")
    versions = [task.version]

    def change(action):
        action()
        versions.append(task.version)

    change(lambda: task_service.add_comment(owner, task, "Comments are not in the form"))
    change(lambda: task_service.toggle_subtask(owner, task, task_service.add_subtask(owner, task, "Step").id))
    change(lambda: task_service.move_task(owner, task, todo.id, 1))
    change(lambda: task_service.update_task(owner, task, "Versioned", "", "medium", None, [], []))  # no change
    change(lambda: task_service.update_task(owner, task, "Versioned", "", "medium", None, [member.id], []))
    change(lambda: task_service.update_task(owner, task, "Versioned", "", "medium", None, [member.id], [bug.id]))
    change(lambda: task_service.update_task(owner, task, "Renamed", "", "medium", None, [member.id], [bug.id]))
    change(lambda: task_service.move_task(owner, task, done.id))
    change(lambda: task_service.set_archived(owner, task, True))
    change(lambda: task_service.set_archived(owner, task, False))
    assert versions == [1, 1, 1, 1, 1, 2, 3, 4, 5, 6, 7]


EDITED_MEANWHILE = "was changed by someone else while you were editing"


def test_removing_a_member_outdates_the_task_forms_that_assign_them(team):
    """Regression: removing a member (also when they leave) unassigned them without counting it as a
    change of the task. A panel opened before then refused to save with "Tasks can only be assigned to project
    members.", and once they were added again it re-assigned them unseen, notified them and credited the saver."""
    project, owner, member = team["project"], team["owner"], team["member"]
    task = task_service.create_task(owner, project, "Release notes", assignee_ids=[member.id])
    opened = task.version
    project_service.remove_member(owner, project, member.id)
    assert task.version == opened + 1

    def save_the_open_form():
        task_service.update_task(owner, task, "Release notes", "My notes", "medium", None, [member.id], [],
                                 version=opened)

    with pytest.raises(Conflict, match=EDITED_MEANWHILE):
        save_the_open_form()
    project_service.add_member(owner, project, member.email)
    assigned = [n.kind for n in member.notifications].count("assigned")
    with pytest.raises(Conflict, match=EDITED_MEANWHILE):
        save_the_open_form()
    assert (task.assignees, task.description) == ([], "")
    assert [n.kind for n in member.notifications].count("assigned") == assigned


def test_deleting_a_label_outdates_the_task_forms_that_show_it(team):
    """A label deletion took the label off its tasks without counting it as a change of them, so a panel opened
    before refused to save with "Unknown label for this project." instead of saying that the task changed."""
    project, owner = team["project"], team["owner"]
    bug = next(lbl for lbl in project.labels if lbl.name == "Bug")
    task = task_service.create_task(owner, project, "Crash on save", label_ids=[bug.id])
    other = task_service.create_task(owner, project, "Unlabelled")
    opened, untouched = task.version, other.version
    stage_service.delete_label(owner, project, bug.id)
    assert (task.version, other.version) == (opened + 1, untouched)
    with pytest.raises(Conflict, match=EDITED_MEANWHILE):
        task_service.update_task(owner, task, "Crash on save", "Steps", "high", None, [], [bug.id], version=opened)
    assert (task.labels, task.priority) == ([], "medium")


def test_a_stale_form_naming_a_stage_deleted_meanwhile_is_a_conflict(team):
    """A stale panel whose task's stage was deleted meanwhile was refused with "Stage not found.", although the
    deletion moved the task and changed its version: the posted stage was looked up before the version check."""
    project, owner = team["project"], team["owner"]
    todo = next(s for s in project.stages if s.name == "To Do")
    review = stage_service.add_stage(owner, project, "Review")
    task = task_service.create_task(owner, project, "Ship it", review.id)
    opened = task.version
    stage_service.delete_stage(owner, project, review.id, todo.id)
    with pytest.raises(Conflict, match=EDITED_MEANWHILE):
        task_service.update_task(owner, task, "Ship it", "Notes", "medium", None, [], [], review.id, version=opened)
    assert (task.stage, task.description) == (todo, "")
    with pytest.raises(NotFound, match="Stage not found."):  # a current form that names no stage of the project
        task_service.update_task(owner, task, "Ship it", "Notes", "medium", None, [], [], review.id,
                                 version=task.version)


def test_a_stale_task_panel_cannot_undo_a_teammates_move(browser, team):
    """Optimistic locking through the browser: the panel's form carries its version, and the stale save is refused."""
    project, owner, member = team["project"], team["owner"], team["member"]
    todo, done = (next(s for s in project.stages if s.name == name) for name in ("To Do", "Done"))
    task = task_service.create_task(owner, project, "Release notes", assignee_ids=[member.id])
    olivia, mia = browser(), browser()
    login(olivia, owner.email)
    login(mia, member.email)
    panel_url = f"/projects/{project.id}?task={task.id}"
    version = re.search(r'name="version" value="(\d+)"', olivia.get(panel_url).get_data(as_text=True))[1]
    assert mia.post(f"/api/tasks/{task.id}/move", json={"stage_id": done.id, "position": 0}).status_code == 200
    stale_form = {"title": "Release notes", "stage_id": todo.id, "priority": "medium", "due_date": "",
                  "assignees": [member.id], "description": "Draft is in the wiki", "version": version}
    response = olivia.post(f"/tasks/{task.id}", data=stale_form, headers={"Referer": f"http://localhost{panel_url}"})
    page = response.get_data(as_text=True)
    assert response.status_code == 409                           # the panel again, which now shows Done
    assert "WEB-1 was changed by someone else while you were editing" in page and 'class="tag ok">Done' in page
    db.session.expire_all()                              # the requests ran in sessions of their own
    assert (task.stage, task.description, task.assignees) == (done, "", [member])
    assert task.completed_at is not None
    assert [a.action for a in db.session.scalars(db.select(ActivityLog).where(ActivityLog.actor_id == owner.id))
            ][-1] == "task.created"


def test_search_lists_the_most_recently_changed_tasks_first(team):
    """Regression: assignee and label edits, comments and checklist changes did not count as updates, while
    renumbering a column made every card in it "recently updated"."""
    project, owner, member = team["project"], team["owner"], team["member"]
    todo = next(s for s in project.stages if s.name == "To Do")
    tasks = [task_service.create_task(owner, project, f"Report {n}") for n in "ABCD"]
    for day, task in enumerate(tasks, start=1):
        task.updated_at = datetime(2000, 1, day)         # changed long ago, A first
    db.session.commit()

    def search():
        return [t.title[-1] for t in task_service.search_all(owner, TaskFilter({"q": "report"}, owner))]

    assert search() == list("DCBA")
    task_service.update_task(owner, tasks[0], "Report A", "", "medium", None, [member.id], [])
    assert search() == list("ADCB")
    task_service.add_comment(owner, tasks[1], "Any news?")
    assert search() == list("BADC")
    task_service.add_subtask(owner, tasks[2], "Check the numbers")
    assert search() == list("CBAD")
    unchanged = [t.updated_at for t in tasks[:3]]
    task_service.move_task(owner, tasks[3], todo.id, 0)  # D to the top: A, B and C are only renumbered
    assert search() == list("DCBA") and [t.updated_at for t in tasks[:3]] == unchanged
    task_service.delete_task(owner, tasks[3])
    assert [t.updated_at for t in tasks[:3]] == unchanged and [t.position for t in tasks[:3]] == [0, 1, 2]


def test_comments_and_mentions(team):
    project, owner, member, admin = team["project"], team["owner"], team["member"], team["admin"]
    task = task_service.create_task(owner, project, "Discuss", assignee_ids=[admin.id])
    task_service.add_comment(owner, task, "Hey @mia can you look? cc @nobody")
    assert [n.kind for n in member.notifications].count("mentioned") == 1
    assert [n.kind for n in admin.notifications].count("commented") == 1
    with pytest.raises(ValidationError):
        task_service.add_comment(owner, task, "  ")
    comment = task.comments[0]
    with pytest.raises(PermissionDenied):
        task_service.delete_comment(member, task, comment.id)
    task_service.delete_comment(owner, task, comment.id)
    assert task.comments == []


def test_comments_count_a_line_break_once_as_the_browser_does(logged_in, project, owner):
    """Regression: the text area's maxlength counts a line break once, but browsers send it as CRLF, so a comment
    the browser accepted (2,000 characters with 19 line breaks) was refused and lost."""
    task = task_service.create_task(owner, project, "Discuss")
    typed = ("x" * 99 + "\r\n") * 19 + "x" * 100        # 2,000 characters as the browser counts them
    response = logged_in.post(f"/tasks/{task.id}/comments", data={"body": typed}, follow_redirects=True)
    assert "Comment must be" not in response.get_data(as_text=True)
    assert [len(c.body) for c in task.comments] == [2000] and "\r" not in task.comments[0].body
    with pytest.raises(ValidationError, match="between 1 and 2000"):
        task_service.add_comment(owner, task, typed + "x")
    with pytest.raises(ValidationError, match="between 1 and 2000"):
        task_service.add_comment(owner, task, "\r\n \r\n")


@pytest.fixture()
def world_team(team, make_user):
    """``team`` plus members whose first names are written with letters beyond ASCII."""
    owner, project = team["owner"], team["project"]
    for name, email in (("José Ramírez", "jr@lanes.test"), ("محمد علي", "m.ali@lanes.test"),
                        ("Zoë Weiß", "zw@lanes.test"), ("Jean Valjean", "jv@lanes.test"),
                        ("Jean-Luc Picard", "jlp@lanes.test"), ("İlker Öz", "io@lanes.test")):
        project_service.add_member(owner, project, make_user(name, email).email)
    return team


@pytest.mark.parametrize("text, names", [
    ("@José can you check?", ["José"]),
    ("@JOSÉ please", ["José"]),
    ("@José typed with a combining accent", ["José"]),
    ("@محمد please review", ["محمد"]),
    ("شكرا @محمد، تم", ["محمد"]),
    ("@zoë.", ["Zoë"]),
    ("@ZOË's turn", ["Zoë"]),
    ("@İlker and @jlp", ["İlker", "Jean-Luc"]),
    ("@ilker, as most keyboards type it", ["İlker"]),       # "İ" folds to "i" and a combining dot above
    ("@ILKER please", ["İlker"]),
    ("@Ilker, i\u0307 typed as two characters: @i\u0307lker", ["İlker"]),
    ("@jean-luc, not @jean", ["Jean-Luc", "Jean"]),
    ("(@mia) and @m.ali.", ["Mia", "محمد"]),
    ("@Jos, @jose, @miami, @mia.bob, @mia_b, @nobody", []),
    ("write to mia@lanes.test", []),
])
def test_mentions_match_first_names_in_any_script_and_case(world_team, text, names):
    """Regression: only ASCII letters were read after "@", so "@José" became "@Jos" and "@محمد" nothing:
    those members could not be mentioned by their first name (FR-16)."""
    project, owner = world_team["project"], world_team["owner"]
    task_service.add_comment(owner, task_service.create_task(owner, project, "Discuss"), text)
    mentioned = db.session.scalars(db.select(Notification).where(Notification.kind == "mentioned")
                                   .order_by(Notification.id))
    assert [notification.user.first_name for notification in mentioned] == names


def test_mentioned_members_are_notified_and_their_mentions_highlighted(world_team, client):
    project, owner, admin = world_team["project"], world_team["owner"], world_team["admin"]
    by_first_name = {member.first_name: member for member in project.members}
    jose, mohamed, zoe = by_first_name["José"], by_first_name["محمد"], by_first_name["Zoë"]
    task = task_service.create_task(owner, project, "Release", assignee_ids=[zoe.id, admin.id])
    task_service.add_comment(owner, task, "@José can you check? @محمد please review, @Zoë and @Olivia too. "
                                          "Mail nobody@lanes.test, not @nobody")
    kinds = {user.first_name: [n.kind for n in user.notifications if n.kind in ("mentioned", "commented")]
             for user in (jose, mohamed, zoe, admin, owner)}
    assert kinds == {"José": ["mentioned"], "محمد": ["mentioned"], "Zoë": ["mentioned"], "Adam": ["commented"],
                     "Olivia": []}                       # mentioned assignee: once; the author: never
    login(client, owner.email)
    page = client.get(f"/projects/{project.id}?task={task.id}").get_data(as_text=True)
    assert re.findall(r'<span class="mention">([^<]*)</span>', page) == ["@José", "@محمد", "@Zoë", "@Olivia"]
    assert "nobody@lanes.test, not @nobody" in page


def test_filters(team):
    project, owner, member = team["project"], team["owner"], team["member"]
    bug = next(lbl for lbl in project.labels if lbl.name == "Bug")
    task_service.create_task(owner, project, "Fix login bug", priority="high", label_ids=[bug.id],
                             assignee_ids=[member.id])
    task_service.create_task(owner, project, "Write docs", due_date=(date.today() - timedelta(days=2)).isoformat())
    c = task_service.create_task(owner, project, "Plan sprint")
    task_service.set_archived(owner, c, True)

    def run(**args):
        grouped = task_service.board_tasks(project, TaskFilter(args, member))
        return {t.title for tasks in grouped.values() for t in tasks}

    assert run() == {"Fix login bug", "Write docs"}
    assert run(q="login") == {"Fix login bug"}
    assert run(q="WEB-2") == {"Write docs"}
    assert run(assignee="me") == {"Fix login bug"}
    assert run(assignee="none") == {"Write docs"}
    assert run(label=str(bug.id)) == {"Fix login bug"}
    assert run(priority="high") == {"Fix login bug"}
    assert run(due="overdue") == {"Write docs"}
    assert run(archived="1") == {"Fix login bug", "Write docs", "Plan sprint"}
    assert run(assignee=f"+{member.id}") == run(label="-1") == run()     # not ids: the filter is ignored


@pytest.mark.parametrize("value, expected", [
    ("12", 12), (12, 12), ("٣", 3), ("١٢", 12), ("0000000001", 1), ("2147483647", 2147483647),
    ("-1", None), ("+3", None), (" 3", None), ("3_0", None), ("1.0", None), (1.0, None), (True, None),
    ("²", None), ("①", None), ("", None), (None, None),
    ("0", None), (0, None), ("2147483648", None), (2**63, None), ("9" * 25, None), ("9" * 5000, None),
])
def test_parse_id_accepts_only_decimal_digits_of_an_id(value, expected):
    """A superscript "²" passed the old isdigit() checks and then crashed int(); signs and spaces were never ids.
    Regression: ids are whole numbers from 1 to 2**31 - 1, and 5,000 digits crashed int() (a 500)."""
    assert parse_id(value) == expected


def test_due_filters_leave_out_done_tasks(project, owner):
    """A task in a done stage is no longer overdue or due, on the board and in the global search."""
    today = date.today()
    done = next(s for s in project.stages if s.is_done)
    for title, days in (("late", -2), ("today", 0), ("next week", 6), ("next month", 30)):
        due = (today + timedelta(days=days)).isoformat()
        task_service.create_task(owner, project, f"Open, {title}", due_date=due)
        finished = task_service.create_task(owner, project, f"Done, {title}", due_date=due)
        task_service.move_task(owner, finished, done.id, 0)
    task_service.create_task(owner, project, "Open, no date")

    def board(due):
        grouped = task_service.board_tasks(project, TaskFilter({"due": due}, owner))
        return {t.title for tasks in grouped.values() for t in tasks}

    def search(due):
        return {t.title for t in task_service.search_all(owner, TaskFilter({"due": due}, owner))}

    for run in (board, search):
        assert run("overdue") == {"Open, late"}
        assert run("soon") == {"Open, today"}
        assert run("week") == {"Open, today", "Open, next week"}
        assert run("none") == {"Open, no date"}


def test_global_search_only_my_projects(team, make_user):
    from services import project_service
    owner = team["owner"]
    task_service.create_task(owner, team["project"], "Secret roadmap")
    outsider = make_user()
    other = project_service.create_project(outsider, "Other Team")
    task_service.create_task(outsider, other, "Secret plan")
    titles = {t.title for t in task_service.search_all(owner, TaskFilter({"q": "secret"}, owner))}
    assert titles == {"Secret roadmap"}


def test_my_tasks_groups(team):
    project, owner, member = team["project"], team["owner"], team["member"]
    today = date.today()
    task_service.create_task(owner, project, "Late", due_date=(today - timedelta(days=3)).isoformat(),
                             assignee_ids=[member.id])
    task_service.create_task(owner, project, "Tomorrow", due_date=(today + timedelta(days=1)).isoformat(),
                             assignee_ids=[member.id])
    task_service.create_task(owner, project, "Someday", assignee_ids=[member.id])
    task_service.create_task(owner, project, "Not mine")
    groups = task_service.my_tasks(member)
    assert [t.title for t in groups["overdue"]] == ["Late"]
    assert [t.title for t in groups["soon"]] == ["Tomorrow"]
    assert [t.title for t in groups["none"]] == ["Someday"]
