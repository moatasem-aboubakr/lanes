"""Role-based access control for projects (FR-06, NFR-02).

Each permission maps to the *minimum* role that holds it. Because roles are
ordered (viewer < member < admin < owner) a higher role automatically has
every permission of the lower ones.
"""
from collections.abc import Iterator
from contextlib import contextmanager

import repositories
from models import Role
from repositories import transaction
from .errors import NotFound, PermissionDenied, ValidationError

PERMISSIONS: dict[str, str] = {
    "project:view": Role.VIEWER,
    "project:export": Role.VIEWER,
    "task:create": Role.MEMBER,
    "task:edit": Role.MEMBER,
    "task:move": Role.MEMBER,
    "task:comment": Role.MEMBER,
    "task:delete_any": Role.ADMIN,
    "stage:manage": Role.ADMIN,
    "label:manage": Role.ADMIN,
    "member:manage": Role.ADMIN,
    "project:edit": Role.ADMIN,
    "project:archive": Role.ADMIN,
    "project:delete": Role.OWNER,
}
# An archived project is read-only until it is restored (FR-04): it can still be viewed, exported, restored and
# deleted, and its members can leave it (which needs no permission).
ALLOWED_WHEN_ARCHIVED = frozenset({"project:view", "project:export", "project:archive", "project:delete"})
READ_ONLY = "Archived projects are read-only. Restore the project in Settings to make changes."


def role_of(user, project) -> str | None:
    membership = project.membership_for(user)
    return membership.role if membership else None


def can(user, project, permission: str) -> bool:
    required = PERMISSIONS[permission]
    role = role_of(user, project)
    if role is None:
        return False
    return Role.rank(role) >= Role.rank(required)


def require(user, project, permission: str) -> None:
    """Raise unless ``user`` holds ``permission`` on ``project`` and the project allows it now.

    Non-members get 404 rather than 403 so project ids cannot be probed. An archived project refuses
    every change except restoring and deleting it.
    """
    if role_of(user, project) is None:
        raise NotFound("Project not found.")
    if not can(user, project, permission):
        raise PermissionDenied()
    if permission not in ALLOWED_WHEN_ARCHIVED:
        require_writable(project)


def require_writable(project) -> None:
    """Raise when ``project`` is archived, so read-only (FR-04)."""
    if project.is_archived:
        raise ValidationError(READ_ONLY)


@contextmanager
def locked(project) -> Iterator[None]:
    """The unit of work of a change to ``project`` or to what belongs to it (NFR-04).

    It takes the project's write lock first, so the changes to a project run one at a time, each seeing what the
    previous ones committed: the lock reads the project afresh.
    """
    with transaction():
        repositories.projects.lock(project)
        yield


@contextmanager
def changing(project) -> Iterator[None]:
    """``locked`` for a change that an archived project refuses (FR-04): once the lock has read the project afresh,
    it is checked again to be writable, so a change that was already on its way when an admin archived the project
    is refused, instead of being written into the read-only project."""
    with locked(project):
        require_writable(project)
        yield


def allowed(user, project, permission: str) -> bool:
    """True exactly when ``require(user, project, permission)`` passes: the role holds the permission, and the
    project is not archived unless the permission is one an archived project still allows."""
    return can(user, project, permission) and (permission in ALLOWED_WHEN_ARCHIVED or not project.is_archived)


def capabilities(user, project) -> dict[str, bool]:
    """Every permission as a boolean for the views, which show a control only when the server accepts its action
    (FR-06): so an archived project offers no editing controls (FR-04)."""
    return {name.replace(":", "_"): allowed(user, project, name) for name in PERMISSIONS}
