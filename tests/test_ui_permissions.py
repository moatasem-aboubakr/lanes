"""The pages offer only what the server accepts (FR-06 "Buttons a user cannot use are hidden"; FR-04 "the
interface hides all other editing controls" of an archived project). Each control comes from the same rule
as the action it triggers, and these tests compare the two for every role."""
import re

import pytest

from conftest import login
from models import Role
from services import permissions, project_service, task_service
from services.errors import ServiceError

ROLES = ("owner", "admin", "member", "viewer")


def _accepted(action) -> bool:
    try:
        action()
    except ServiceError:
        return False
    return True


def _page(browser, user, path) -> str:
    client = browser()
    login(client, user.email)
    response = client.get(path)
    assert response.status_code == 200, path
    return response.get_data(as_text=True)


@pytest.mark.parametrize("archived", [False, True])
def test_the_views_capabilities_are_what_the_server_accepts(team, archived):
    """Regression: capabilities() looked at the role only, so in an archived project every template had
    to add the archived check itself, and the comment-delete button did not."""
    project = team["project"]
    if archived:
        project_service.set_archived(team["owner"], project, True)
    for role in ROLES:
        offered = permissions.capabilities(team[role], project)
        for permission in permissions.PERMISSIONS:
            accepted = _accepted(lambda: permissions.require(team[role], project, permission))
            assert offered[permission.replace(":", "_")] is accepted, (role, permission, archived)


def test_an_archived_projects_task_panel_offers_no_comment_deletion(browser, team):
    """Regression: the panel of an archived project still showed "Delete comment" to its author and to
    admins (the server now refuses it)."""
    project, owner, member = team["project"], team["owner"], team["member"]
    task = task_service.create_task(owner, project, "Frozen")
    mine = task_service.add_comment(owner, task, "Owner's comment")
    theirs = task_service.add_comment(member, task, "Member's comment")
    panel = f"/projects/{project.id}?task={task.id}"
    delete = f"/tasks/{task.id}/comments/{{}}/delete"
    owner_page, member_page = _page(browser, owner, panel), _page(browser, member, panel)
    assert delete.format(mine.id) in owner_page and delete.format(theirs.id) in owner_page
    assert delete.format(theirs.id) in member_page and delete.format(mine.id) not in member_page

    project_service.set_archived(owner, project, True)
    for user in (owner, member):
        page = _page(browser, user, panel)
        assert delete.format(mine.id) not in page and delete.format(theirs.id) not in page
        assert "Delete comment" not in page and 'name="body"' not in page and "Save changes" not in page


def test_the_comment_controls_follow_delete_comment(team):
    """can_delete_comment, which decides the panel's Delete buttons, agrees with delete_comment itself."""
    project, owner = team["project"], team["owner"]
    task = task_service.create_task(owner, project, "Discussed")
    for archived in (False, True):
        for author_role in ("owner", "admin", "member"):
            for actor_role in ROLES:
                project_service.set_archived(owner, project, False)
                comment = task_service.add_comment(team[author_role], task, f"By the {author_role}")
                project_service.set_archived(owner, project, archived)
                offered = task_service.can_delete_comment(team[actor_role], comment)
                accepted = _accepted(lambda: task_service.delete_comment(team[actor_role], task, comment.id))
                assert offered is accepted, (actor_role, author_role, archived)
                assert offered is (not archived and (actor_role in ("owner", "admin") or actor_role == author_role))


def _member_controls(page: str, project_id: int, user_id: int) -> tuple[bool, bool]:
    base = f"/projects/{project_id}/members/{user_id}"
    return f'action="{base}/role#members"' in page, f'action="{base}/remove#members"' in page


def test_admins_see_no_role_or_remove_controls_for_other_admins_or_the_owner(browser, team, make_user):
    """Regression: an admin saw a role selector and a Remove button for another admin, which the server always
    refused ("Only the owner can change another admin's role.")."""
    project, owner, admin = team["project"], team["owner"], team["admin"]
    second = make_user("Bea Admin", "bea@lanes.test")
    project_service.add_member(owner, project, second.email, Role.ADMIN)
    settings = f"/projects/{project.id}/settings"
    as_admin = _page(browser, admin, settings)
    assert _member_controls(as_admin, project.id, second.id) == (False, False)
    assert _member_controls(as_admin, project.id, owner.id) == (False, False)
    assert _member_controls(as_admin, project.id, team["member"].id) == (True, True)
    assert _member_controls(as_admin, project.id, team["viewer"].id) == (True, True)
    as_owner = _page(browser, owner, settings)
    assert _member_controls(as_owner, project.id, second.id) == (True, True)
    assert _member_controls(as_owner, project.id, admin.id) == (True, True)
    assert _member_controls(as_owner, project.id, owner.id) == (False, False)


@pytest.mark.parametrize("archived", [False, True])
def test_the_member_controls_follow_change_role_and_remove_member(team, make_user, archived):
    """can_manage_member, which decides the Settings controls, agrees with change_role and remove_member for
    every actor and every other member (leaving is the separate Leave button)."""
    project, owner = team["project"], team["owner"]
    second = make_user("Bea Admin", "bea@lanes.test")
    project_service.add_member(owner, project, second.email, Role.ADMIN)
    people = [owner, team["admin"], second, team["member"], team["viewer"]]
    if archived:
        project_service.set_archived(owner, project, True)
    for actor in people:
        for target in (person for person in people if person is not actor):
            role = project.membership_for(target).role
            offered = project_service.can_manage_member(actor, project, project.membership_for(target))
            other = Role.MEMBER if role == Role.VIEWER else Role.VIEWER
            assert _accepted(lambda: project_service.change_role(actor, project, target.id, other)) is offered
            if offered:
                project_service.change_role(owner, project, target.id, role)
            assert _accepted(lambda: project_service.remove_member(actor, project, target.id)) is offered
            if offered:
                project_service.add_member(owner, project, target.email, role)


def test_role_changes_need_the_save_button(browser, team):
    """Regression: the role <select> submitted itself on "change", which Edge and Chrome fire on every arrow
    key, so one ArrowDown promoted a member to admin. The role form now has an explicit Save button."""
    project, member = team["project"], team["member"]
    page = _page(browser, team["owner"], f"/projects/{project.id}/settings")
    form = re.search(rf'<form[^>]*action="/projects/{project.id}/members/{member.id}/role#members".*?</form>', page,
                     re.S)
    assert form and "data-autosubmit" not in form.group(0)
    assert f'type="submit" aria-label="Save the role of {member.name}">Save</button>' in form.group(0)


@pytest.mark.parametrize("role, restorable", [("owner", True), ("admin", True), ("member", False), ("viewer", False)])
def test_home_offers_restore_only_to_those_who_can_restore(browser, team, role, restorable):
    """Regression: every member saw "Restore" on Home's archived list, a dead end for members and viewers."""
    project = team["project"]
    project_service.set_archived(team["owner"], project, True)
    home = _page(browser, team[role], "/home")
    assert "1 archived project" in home
    assert (f'href="/projects/{project.id}/settings#danger">Restore</a>' in home) is restorable
    assert ('<span class="small faint">Read-only</span>' in home) is not restorable


@pytest.mark.parametrize("archived", [False, True])
@pytest.mark.parametrize("role, can_archive", [("owner", True), ("admin", True), ("member", False), ("viewer", False)])
def test_settings_offer_archiving_only_to_those_who_can(browser, team, role, can_archive, archived):
    """Regression: Settings showed "Restore project / Make the board editable again." (or "Archive project")
    to members and viewers, who have no such button; only admins get the danger zone now."""
    project = team["project"]
    if archived:
        project_service.set_archived(team["owner"], project, True)
    page = _page(browser, team[role], f"/projects/{project.id}/settings")
    assert ('id="danger"' in page) is can_archive and ('href="#danger"' in page) is can_archive
    assert ("Restore project" in page) is (can_archive and archived)
    assert ("Archive project" in page) is (can_archive and not archived)
    assert ("Only an admin or the owner can restore it." in page) is (archived and not can_archive)
