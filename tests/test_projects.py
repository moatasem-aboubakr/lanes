"""FR-04 Projects, FR-05 Membership, FR-06 Role-based access."""
import re

import pytest

from models import Membership, Project, Role
from services import analytics_service, permissions, project_service, stage_service, task_service
from services.errors import Conflict, NotFound, PermissionDenied, ValidationError
from conftest import login


def test_create_project_sets_owner_default_stages_and_labels(project, owner):
    assert project.key == "WEB"
    assert project.membership_for(owner).role == Role.OWNER
    assert [s.name for s in project.stages] == ["To Do", "In Progress", "Done"]
    assert [s.is_done for s in project.stages] == [False, False, True]
    assert {lbl.name for lbl in project.labels} == {"Bug", "Feature", "Design"}


def test_project_key_is_derived_and_validated(owner):
    assert project_service.create_project(owner, "Mobile App MVP").key == "MAM"
    with pytest.raises(ValidationError):
        project_service.create_project(owner, "X")
    with pytest.raises(ValidationError):
        project_service.create_project(owner, "Valid Name", key="1BAD")


@pytest.mark.parametrize("name, key", [
    ("Mobile App MVP", "MAM"), ("Website", "WEB"), ("Q & A", "QA"), ("Über Cool", "UC"), ("Ünïcödé", "UNI"),
    ("2024 Plan", "PLA"), ("C#", "PRJ"), ("C++", "PRJ"), ("R!", "PRJ"), ("2024", "PRJ"), ("مشروع الويب", "PRJ"),
])
def test_a_derived_key_always_follows_the_key_rule(owner, name, key):
    """Regression: "C#" and "C++" derived the one-letter key "C" and "2024 Plan" the key "2P",
    so a project created without a key was refused with an error about a key nobody typed."""
    assert project_service.create_project(owner, name).key == key


def test_a_project_named_c_sharp_can_be_created_without_a_key(logged_in):
    response = logged_in.post("/projects/new", data={"name": "C#", "key": "", "description": ""})
    assert response.status_code == 302 and Project.query.one().key == "PRJ"


def test_overlong_project_descriptions_are_refused_not_cut(owner):
    """Regression: a description over 2,000 characters was silently cut to its first 2,000."""
    with pytest.raises(ValidationError, match="at most 2,000 characters"):
        project_service.create_project(owner, "Too long", "x" * 2001)
    project = project_service.create_project(owner, "Fits", ("y" * 99 + "\r\n") * 19 + "y" * 100)
    assert len(project.description) == 2000 and "\r" not in project.description
    with pytest.raises(ValidationError, match="at most 2,000 characters"):
        project_service.update_project(owner, project, "Fits", "z" * 2001, None, None)
    assert project.description.startswith("y")


def test_update_archive_and_delete_project(team):
    project, owner, admin, member = team["project"], team["owner"], team["admin"], team["member"]
    project_service.update_project(admin, project, "Site v2", "new", "SITE", "#3567c9")
    assert project.name == "Site v2" and project.key == "SITE"
    with pytest.raises(PermissionDenied):
        project_service.update_project(member, project, "Nope", "", None, None)

    project_service.set_archived(admin, project, True)
    assert project not in project_service.projects_for(owner)
    with pytest.raises(ValidationError):  # archived projects are read-only
        task_service.create_task(owner, project, "Blocked")

    with pytest.raises(PermissionDenied):
        project_service.delete_project(admin, project, "Site v2")   # only the owner
    with pytest.raises(ValidationError):
        project_service.delete_project(owner, project, "wrong name")
    project_service.delete_project(owner, project, "Site v2")
    assert Project.query.count() == 0


def test_add_member_rules(team, make_user):
    project, owner, member = team["project"], team["owner"], team["member"]
    with pytest.raises(NotFound):
        project_service.add_member(owner, project, "nobody@lanes.test")
    with pytest.raises(Conflict):
        project_service.add_member(owner, project, member.email)
    with pytest.raises(PermissionDenied):
        project_service.add_member(member, project, make_user().email)
    with pytest.raises(ValidationError):
        project_service.add_member(owner, project, make_user().email, Role.OWNER)


def test_change_role_and_remove_member(team):
    project, owner, admin, member = team["project"], team["owner"], team["admin"], team["member"]
    project_service.change_role(admin, project, member.id, Role.VIEWER)
    assert permissions.role_of(member, project) == Role.VIEWER
    with pytest.raises(PermissionDenied):
        project_service.change_role(admin, project, owner.id, Role.MEMBER)
    with pytest.raises(PermissionDenied):
        project_service.remove_member(admin, project, owner.id)
    project_service.change_role(owner, project, member.id, Role.ADMIN)
    with pytest.raises(PermissionDenied):   # admins cannot remove other admins
        project_service.remove_member(admin, project, member.id)
    project_service.remove_member(owner, project, member.id)
    assert project.membership_for(member) is None


def test_admin_cannot_change_another_admin(team, make_user):
    project, owner, admin = team["project"], team["owner"], team["admin"]
    other = make_user()
    project_service.add_member(owner, project, other.email, Role.ADMIN)
    with pytest.raises(PermissionDenied):
        project_service.change_role(admin, project, other.id, Role.VIEWER)
    project_service.change_role(owner, project, other.id, Role.VIEWER)     # owner may
    assert permissions.role_of(other, project) == Role.VIEWER


def test_deleting_project_removes_its_notifications(team):
    from models import ActivityLog, Notification
    project, owner, member = team["project"], team["owner"], team["member"]
    task_service.create_task(owner, project, "Ping", assignee_ids=[member.id])
    assert Notification.query.filter_by(project_id=project.id).count() > 0
    project_service.delete_project(owner, project, project.name)
    assert Notification.query.count() == 0 and ActivityLog.query.count() == 0


def test_removed_member_is_unassigned(team):
    project, owner, member = team["project"], team["owner"], team["member"]
    task = task_service.create_task(owner, project, "Write tests", assignee_ids=[member.id])
    project_service.remove_member(owner, project, member.id)
    assert member not in task.assignees
    assert Membership.query.filter_by(project_id=project.id, user_id=member.id).first() is None


def test_member_can_leave_but_owner_cannot(team):
    project, owner, member = team["project"], team["owner"], team["member"]
    project_service.remove_member(member, project, member.id)
    assert project.membership_for(member) is None
    with pytest.raises(PermissionDenied):
        project_service.remove_member(owner, project, owner.id)


@pytest.mark.parametrize("role,allowed", [
    ("viewer", {"project:view", "project:export"}),
    ("member", {"project:view", "project:export", "task:create", "task:edit", "task:move", "task:comment"}),
])
def test_permission_matrix(team, role, allowed):
    user, project = team[role], team["project"]
    granted = {p for p in permissions.PERMISSIONS if permissions.can(user, project, p)}
    assert granted == allowed


def test_outsider_gets_not_found(team, make_user):
    outsider = make_user()
    with pytest.raises(NotFound):
        project_service.get_project(outsider, team["project"].id)


def test_an_archived_project_refuses_every_change_but_restoring_deleting_and_leaving(team, make_user):
    """Regression: only task creation checked the archived flag; tasks, moves, comments, checklists, stages,
    labels, members and settings could all still be changed on the server."""
    project, owner, member, viewer = team["project"], team["owner"], team["member"], team["viewer"]
    todo, doing, done = sorted(project.stages, key=lambda s: s.position)
    task = task_service.create_task(member, project, "Frozen")
    step = task_service.add_subtask(member, task, "Step")
    comment = task_service.add_comment(member, task, "My own comment")
    label = project.labels[0]
    newcomer = make_user()
    project_service.set_archived(owner, project, True)
    changes = {
        "create a task": lambda: task_service.create_task(member, project, "New"),
        "edit a task": lambda: task_service.update_task(member, task, "Edited", "", "high", None),
        "move a task": lambda: task_service.move_task(member, task, done.id),
        "archive a task": lambda: task_service.set_archived(member, task, True),
        "delete a task": lambda: task_service.delete_task(member, task),
        "add a checklist item": lambda: task_service.add_subtask(member, task, "Another step"),
        "tick a checklist item": lambda: task_service.toggle_subtask(member, task, step.id),
        "delete a checklist item": lambda: task_service.delete_subtask(member, task, step.id),
        "comment": lambda: task_service.add_comment(member, task, "Hello?"),
        "delete one's own comment": lambda: task_service.delete_comment(member, task, comment.id),
        "add a stage": lambda: stage_service.add_stage(owner, project, "Review"),
        "edit a stage": lambda: stage_service.update_stage(owner, project, todo.id, "Backlog"),
        "reorder the stages": lambda: stage_service.move_stage(owner, project, todo.id, 1),
        "delete a stage": lambda: stage_service.delete_stage(owner, project, doing.id, None),
        "add a label": lambda: stage_service.add_label(owner, project, "Ops", "#3567c9"),
        "delete a label": lambda: stage_service.delete_label(owner, project, label.id),
        "add a member": lambda: project_service.add_member(owner, project, newcomer.email),
        "change a role": lambda: project_service.change_role(owner, project, member.id, Role.VIEWER),
        "remove a member": lambda: project_service.remove_member(owner, project, viewer.id),
        "edit the settings": lambda: project_service.update_project(owner, project, "Renamed", "", None, None),
    }
    for change in changes.values():
        with pytest.raises(ValidationError, match="Archived projects are read-only. Restore the project in Settings"):
            change()
    with pytest.raises(PermissionDenied):            # a role that is too low is still told so first
        task_service.create_task(viewer, project, "Not a member's task")
    assert (task.title, task.stage, len(task.comments), project.name) == ("Frozen", todo, 1, "Website Relaunch")

    assert project_service.get_project(viewer, project.id, "project:export") is project
    assert "Frozen" in analytics_service.export_csv(project)
    project_service.remove_member(viewer, project, viewer.id)                       # leaving is allowed
    project_service.set_archived(owner, project, False)
    task_service.update_task(member, task, "Thawed", "", "high", None)              # editable again
    project_service.set_archived(owner, project, True)
    project_service.delete_project(owner, project, project.name)
    assert Project.query.count() == 0


def test_an_archived_project_refuses_changes_over_http_and_hides_its_settings_form(logged_in, project, owner):
    task = task_service.create_task(owner, project, "Frozen")
    done = next(s for s in project.stages if s.is_done)
    project_service.set_archived(owner, project, True)
    moved = logged_in.post(f"/api/tasks/{task.id}/move", json={"stage_id": done.id, "position": 0})
    assert moved.status_code == 400 and moved.get_json() == {"error": permissions.READ_ONLY}
    settings = logged_in.get(f"/projects/{project.id}/settings").get_data(as_text=True)
    assert 'id="name" name="name" value="Website Relaunch" maxlength="80" required disabled' in settings
    assert ">Save</button>" not in settings and "Restore</button>" in settings
    logged_in.post(f"/projects/{project.id}/archive", data={"archived": "0"})
    assert not project.is_archived


def test_every_settings_form_names_its_section(logged_in, project):
    """Settings errors came back at the top of the page: the redirect went to the Referer, which has no fragment.
    Each form's action now names its section, which the page then opens at, also after a refusal."""
    pid = project.id
    page = logged_in.get(f"/projects/{pid}/settings").get_data(as_text=True).split('<main id="main"', 1)[1]
    actions = re.findall(r'<form method="post" action="([^"]+)"', page)
    sections = {"general", "members", "stages", "labels", "danger"}
    assert actions and all(action.rpartition("#")[2] in sections for action in actions), actions
    assert f"/projects/{pid}/members#members" in actions and f"/projects/{pid}/stages#stages" in actions


def test_a_refused_settings_form_shows_what_was_typed_and_has_the_focus(logged_in, project):
    """A refusal sent the browser back to an empty form: the e-mail of an unknown teammate, a stage's new name or
    the description of the general settings had to be typed again."""
    pid = project.id
    todo, doing, _done = sorted(project.stages, key=lambda s: s.position)
    response = logged_in.post(f"/projects/{pid}/members", data={"email": "Nobody@Lanes.test", "role": "viewer"})
    html = response.get_data(as_text=True)
    assert response.status_code == 404 and "No Lanes account uses that email" in html
    assert re.search(r'name="email" type="email" value="Nobody@Lanes.test"[^>]* autofocus>', html)
    assert re.search(r'<select class="select sm" name="role" aria-label="Role"[^>]*>.*?<option value="viewer" '
                     r'selected>', html, re.S)

    response = logged_in.post(f"/projects/{pid}/stages/{doing.id}", data={"name": "to do", "wip_limit": "3"})
    html = response.get_data(as_text=True)
    assert response.status_code == 409 and "A stage with that name already exists." in html
    stage_form = re.search(rf'action="/projects/{pid}/stages/{doing.id}#stages".*?</form>', html, re.S).group(0)
    assert re.search(r'name="name" value="to do"[^>]* autofocus>', stage_form) and 'value="3"' in stage_form
    assert 'name="name" value="To Do"' in html                       # the other stages show what they are

    general = {"name": "Renamed", "key": "1X", "description": "Kept\r\nacross the refusal", "color": "#3567c9"}
    html = logged_in.post(f"/projects/{pid}/settings/general", data=general).get_data(as_text=True)
    assert "Key must be 2–6 letters or digits" in html and 'value="Renamed"' in html and 'value="1X"' in html
    assert ">Kept\r\nacross the refusal</textarea>" in html and 'value="#3567c9" checked' in html
    assert (project.name, project.key) == ("Website Relaunch", "WEB")
    assert logged_in.get(f"/projects/{pid}/settings").get_data(as_text=True).count("autofocus") == 0


def test_a_refused_settings_form_answers_json_clients_with_json(logged_in, project):
    response = logged_in.post(f"/projects/{project.id}/members", data={"email": "nobody@lanes.test"},
                              headers={"Accept": "application/json"})
    assert response.status_code == 404 and response.get_json() == {
        "error": "No Lanes account uses that email. Ask them to sign up first."}


def test_the_read_only_stage_list_counts_tasks_in_words(client, team):
    """A viewer's Settings listed "In Progress 1 tasks"."""
    project, owner = team["project"], team["owner"]
    todo, doing, _done = sorted(project.stages, key=lambda s: s.position)
    task_service.create_task(owner, project, "One", doing.id)
    for title in ("Two", "Three"):
        task_service.create_task(owner, project, title, todo.id)
    login(client, team["viewer"].email)
    page = client.get(f"/projects/{project.id}/settings").get_data(as_text=True)
    assert ">1 task · WIP 5</span>" in page and ">2 tasks</span>" in page and ">0 tasks</span>" in page


def test_viewer_cannot_create_tasks_over_http(client, team):
    login(client, team["viewer"].email)
    response = client.post(f"/projects/{team['project'].id}/tasks", data={"title": "Sneaky"})
    assert response.status_code == 302                      # redirected back with an error flash
    assert team["project"].task_counter == 0
