"""Demo content for an empty installation (flask --app wsgi load-sample-data).

Everything is created through the services, as people would create it in the app: the permission checks, WIP
limits and validation apply, and the activity log and notifications fill up as they would. The data follows the
format of deployment/database/sample_data.json, which deployment/database/README.md describes; due dates are
counted in days from the day it is loaded, so the board always shows overdue, current and upcoming work.
"""
from dataclasses import dataclass
from datetime import date, timedelta

import repositories
from models import Label, Priority, Project, Stage, User
from repositories import transaction
from . import auth_service, project_service, stage_service, task_service
from .errors import Conflict, ServiceError, ValidationError

NOT_EMPTY = "The database already has users: sample data is only loaded into an empty database."


@dataclass(frozen=True)
class DemoAccount:
    """A sample user as load-sample-data lists them; ``roles`` read "WEB owner", "MOB member", ..."""

    name: str
    email: str
    is_admin: bool
    roles: list[str]


def load(data: dict, today: date | None = None) -> list[DemoAccount]:
    """Create the users and projects that ``data`` describes, all of them or, when anything is refused, nothing,
    with due dates counted from ``today``. Refuses a database that has users, so demo content never mixes with
    real data."""
    if repositories.users.count():
        raise Conflict(NOT_EMPTY)
    today = today or date.today()
    with transaction():
        users = {spec["email"]: auth_service.register(spec["name"], spec["email"], data["password"])
                 for spec in data["users"]}
        projects = [_load_project(spec, users, today) for spec in data["projects"]]
    return [DemoAccount(user.name, user.email, user.is_admin, _roles(user, projects)) for user in users.values()]


def _load_project(spec: dict, users: dict[str, User], today: date) -> Project:
    """One project with its team, extra stages and labels, and its tasks in the order of the file."""
    owner = _user(users, spec["owner"])
    project = project_service.create_project(owner, spec["name"], spec.get("description", ""), spec["key"],
                                             spec.get("color"))
    for member in spec.get("members", []):
        project_service.add_member(owner, project, member["email"], member["role"])
    for stage in spec.get("stages", []):
        stage_service.add_stage(owner, project, stage["name"], stage.get("wip_limit"))
    for label in spec.get("labels", []):
        stage_service.add_label(owner, project, label["name"], label["color"])
    for task in spec["tasks"]:
        try:
            _load_task(project, task, users, today)
        except ServiceError as error:
            raise ValidationError(f"{project.key} task “{task['title']}”: {error.message}") from None
    return project


def _load_task(project: Project, spec: dict, users: dict[str, User], today: date) -> None:
    """One task, created by its author, with its checklist (ticked items included), comments and archived state."""
    author = _user(users, spec["created_by"])
    due_in_days = spec.get("due_in_days")
    task = task_service.create_task(
        author, project, spec["title"], _stage(project, spec["stage"]).id, spec.get("description", ""),
        spec.get("priority", Priority.MEDIUM), None if due_in_days is None else today + timedelta(days=due_in_days),
        [_user(users, email).id for email in spec.get("assignees", [])],
        [_label(project, name).id for name in spec.get("labels", [])], spec.get("estimate"))
    for item in spec.get("checklist", []):
        subtask = task_service.add_subtask(author, task, item["title"])
        if item.get("done"):
            task_service.toggle_subtask(author, task, subtask.id)
    for comment in spec.get("comments", []):
        task_service.add_comment(_user(users, comment["author"]), task, comment["body"])
    if spec.get("archived"):
        task_service.set_archived(author, task, True)


def _user(users: dict[str, User], email: str) -> User:
    if email not in users:
        raise ValidationError(f"No sample user has the e-mail {email}.")
    return users[email]


def _stage(project: Project, name: str) -> Stage:
    stage = next((stage for stage in project.stages if stage.name == name), None)
    if stage is None:
        raise ValidationError(f"{project.key} has no stage named “{name}”.")
    return stage


def _label(project: Project, name: str) -> Label:
    label = next((label for label in project.labels if label.name == name), None)
    if label is None:
        raise ValidationError(f"{project.key} has no label named “{name}”.")
    return label


def _roles(user: User, projects: list[Project]) -> list[str]:
    """The roles of ``user`` in ``projects``, such as "WEB owner"."""
    return [f"{project.key} {membership.role}" for project in projects
            if (membership := project.membership_for(user)) is not None]
