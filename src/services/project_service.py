"""Projects and team membership (FR-04, FR-05, FR-06)."""
import re
import unicodedata

import repositories
from models import PROJECT_COLORS, Label, Membership, Project, Role, Stage, User
from repositories import transaction
from . import permissions
from .errors import Conflict, NotFound, PermissionDenied, ValidationError
from .events import DomainEvent, publish
from .parsing import clean_description, clean_text

DEFAULT_STAGES = [("To Do", None, False), ("In Progress", 5, False), ("Done", None, True)]
DEFAULT_LABELS = [("Bug", "#c0462f"), ("Feature", "#3567c9"), ("Design", "#6a55c2")]
KEY_RULE = re.compile(r"[A-Z][A-Z0-9]{1,5}")  # FR-04: 2-6 letters or digits, starting with a letter
FALLBACK_KEY = "PRJ"
MAX_DESCRIPTION = 2000
# What change_role and remove_member answer for a membership that is protected from the actor, by its role.
ROLE_REFUSALS = {Role.OWNER: "The owner's role cannot be changed.",
                 Role.ADMIN: "Only the owner can change another admin's role."}
REMOVAL_REFUSALS = {Role.OWNER: "The project owner cannot be removed.",
                    Role.ADMIN: "Only the owner can remove an admin."}


# ---------------------------------------------------------------- queries
def projects_for(user, include_archived: bool = False) -> list[Project]:
    return repositories.projects.for_member(user, include_archived)


def get_project(user, project_id: int, permission: str = "project:view") -> Project:
    return _authorized(user, repositories.projects.get(project_id), permission)


def get_project_with_board(user, project_id: int, permission: str = "project:view") -> Project:
    """``get_project`` that also loads what the board and settings pages show: stages, their tasks, labels."""
    return _authorized(user, repositories.projects.get_with_board(project_id), permission)


def _authorized(user, project: Project | None, permission: str) -> Project:
    if project is None:
        raise NotFound("Project not found.")
    permissions.require(user, project, permission)
    return project


# ---------------------------------------------------------------- helpers
def _derive_key(name: str) -> str:
    """The key for a project created without one (FR-04): the initials of the first words ("Mobile App MVP" ->
    MAM), or the start of a single word ("Website" -> WEB).

    Only letters count, without accents ("Über Cool" -> UC), so the key always follows the key rule; a
    name with too few letters ("C#", "2024") gets PRJ.
    """
    letters_only = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    words = re.findall(r"[A-Za-z]+", letters_only)
    key = (words[0][:3] if len(words) == 1 else "".join(word[0] for word in words[:4])).upper()
    return key if KEY_RULE.fullmatch(key) else FALLBACK_KEY


def _validate(name: str, key: str | None, color: str | None):
    name = (name or "").strip()
    if not 2 <= len(name) <= 80:
        raise ValidationError("Project name must be between 2 and 80 characters.")
    key = (key or "").strip().upper()
    if not key:
        key = _derive_key(name)
    elif not KEY_RULE.fullmatch(key):
        raise ValidationError("Key must be 2–6 letters or digits and start with a letter.")
    color = color if color in PROJECT_COLORS else PROJECT_COLORS[0]
    return name, key, color


# ---------------------------------------------------------------- projects
def create_project(owner: User, name: str, description: str = "", key: str | None = None,
                   color: str | None = None) -> Project:
    name, key, color = _validate(name, key, color)
    description = clean_description(description, MAX_DESCRIPTION)
    with transaction():
        project = repositories.projects.add(Project(
            name=name, key=key, description=description, color=color, owner=owner,
            memberships=[Membership(user=owner, role=Role.OWNER)],
            stages=[Stage(name=stage_name, position=index, wip_limit=wip, is_done=done)
                    for index, (stage_name, wip, done) in enumerate(DEFAULT_STAGES)],
            labels=[Label(name=label_name, color=label_color) for label_name, label_color in DEFAULT_LABELS]))
        repositories.flush()  # the event records the new project's id
        publish(DomainEvent("project.created", project, owner, f"created project {project.name}",
                            "project", project.id))
    return project


def update_project(actor: User, project: Project, name: str, description: str, key: str | None,
                   color: str | None) -> Project:
    """Save the settings form; a save that changes nothing is not recorded (FR-17)."""
    permissions.require(actor, project, "project:edit")
    name, key, color = _validate(name, key or project.key, color)
    description = clean_description(description, MAX_DESCRIPTION)
    if (name, key, color, description) == (project.name, project.key, project.color,
                                           clean_text(project.description)):
        return project
    with permissions.changing(project):
        project.name, project.key, project.color, project.description = name, key, color, description
        publish(DomainEvent("project.updated", project, actor, "updated project settings", "project", project.id))
    return project


def set_archived(actor: User, project: Project, archived: bool) -> Project:
    """Archive the project (read-only from then on) or restore it; repeating either changes nothing (FR-04)."""
    permissions.require(actor, project, "project:archive")
    if project.is_archived == archived:  # e.g. a second click, or another admin was quicker
        return project
    verb = "archived" if archived else "restored"
    with transaction():
        project.is_archived = archived
        publish(DomainEvent(f"project.{verb}", project, actor, f"{verb} the project", "project", project.id))
    return project


def delete_project(actor: User, project: Project, confirm_name: str) -> None:
    permissions.require(actor, project, "project:delete")
    if (confirm_name or "").strip() != project.name:
        raise ValidationError("Type the project name exactly to confirm deletion.")
    with transaction():
        repositories.projects.delete(project)  # its notifications go too (ON DELETE CASCADE)


# ---------------------------------------------------------------- members
def add_member(actor: User, project: Project, email: str, role: str = Role.MEMBER) -> Membership:
    permissions.require(actor, project, "member:manage")
    if role not in Role.ASSIGNABLE:
        raise ValidationError("Choose a valid role.")
    user = repositories.users.get_by_email((email or "").strip().lower())
    if user is None:
        raise NotFound("No Lanes account uses that email. Ask them to sign up first.")
    if not user.is_active_account:
        raise ValidationError("That account is deactivated.")
    already_member = f"{user.name} is already a member of this project."
    with permissions.changing(project):
        if project.membership_for(user):
            raise Conflict(already_member)
        membership = repositories.memberships.add(Membership(project=project, user=user, role=role))
        try:
            repositories.flush()
        except repositories.DuplicateError:  # added by a request that did not wait for the lock
            raise Conflict(already_member) from None
        publish(DomainEvent("member.added", project, actor, f"added {user.name} as {role}", "member", user.id,
                            {"user": user}))
    return membership


def _protected(actor: User, project: Project, membership: Membership) -> bool:
    """Whether ``membership`` is out of ``actor``'s reach even when they manage members (FR-06): the owner's
    always, and another admin's unless ``actor`` is the owner."""
    if membership.role == Role.OWNER:
        return True
    return (membership.role == Role.ADMIN and membership.user_id != actor.id
            and permissions.role_of(actor, project) != Role.OWNER)


def can_manage_member(actor: User, project: Project, membership: Membership) -> bool:
    """Whether ``actor`` may change the role of another member's ``membership`` or remove it, exactly as
    change_role and remove_member decide: Settings offers those controls only then (FR-06). Members leave
    rather than remove themselves."""
    return (membership.user_id != actor.id and permissions.allowed(actor, project, "member:manage")
            and not _protected(actor, project, membership))


def change_role(actor: User, project: Project, user_id: int, role: str) -> Membership:
    permissions.require(actor, project, "member:manage")
    if role not in Role.ASSIGNABLE:
        raise ValidationError("Choose a valid role.")
    with permissions.changing(project):
        membership = _membership(project, user_id)
        if _protected(actor, project, membership):
            raise PermissionDenied(ROLE_REFUSALS[membership.role])
        if Role.rank(role) > Role.rank(permissions.role_of(actor, project)):
            raise PermissionDenied("You cannot grant a role higher than your own.")
        if membership.role == role:  # e.g. set meanwhile from another tab: nothing to record
            return membership
        membership.role = role
        publish(DomainEvent("member.role_changed", project, actor,
                            f"changed {membership.user.name}'s role to {role}", "member", user_id))
    return membership


def remove_member(actor: User, project: Project, user_id: int) -> None:
    """Remove a member, or let ``actor`` leave (``user_id`` is their own), which an archived project allows too
    (FR-04). They are unassigned from the project's tasks, whose open task forms are outdated then.

    Leaving takes the project's write lock as removing does, and as every change that assigns members: a request
    on its way that assigns them a task, such as a copy of one of theirs (FR-24), then either commits first, and the
    task is unassigned with the others, or comes after, when they are no member to assign any more (NFR-04).
    """
    leaving = actor.id == user_id
    if not leaving:
        permissions.require(actor, project, "member:manage")
    with permissions.locked(project) if leaving else permissions.changing(project):
        membership = _membership(project, user_id)
        if _protected(actor, project, membership):  # leaving, only the owner is
            raise PermissionDenied(REMOVAL_REFUSALS[membership.role])
        user = membership.user
        for task in repositories.tasks.assigned_in(project, user):
            task.assignees.remove(user)
            task.mark_changed()
        repositories.memberships.delete(membership)
        summary = "left the project" if leaving else f"removed {user.name}"
        publish(DomainEvent("member.removed", project, actor, summary, "member", user_id))


def _membership(project: Project, user_id: int) -> Membership:
    """The membership of user ``user_id`` in ``project``; NotFound when they are no member (or no longer one)."""
    membership = repositories.memberships.get_for(project, user_id)
    if membership is None:
        raise NotFound("Member not found.")
    return membership
