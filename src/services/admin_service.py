"""System administration (FR-22)."""
import repositories
from models import User
from repositories import transaction
from .errors import NotFound, PermissionDenied


def require_admin(user) -> None:
    if not getattr(user, "is_admin", False):
        raise PermissionDenied("Administrators only.")


def list_users(actor, q: str = "") -> list[dict]:
    require_admin(actor)
    users = repositories.users.search(q.strip())
    counts = repositories.memberships.project_counts()
    return [{"user": u, "projects": counts.get(u.id, 0)} for u in users]


def system_stats(actor) -> dict:
    require_admin(actor)
    return {
        "users": repositories.users.count(),
        "active_users": repositories.users.count_active(),
        "projects": repositories.projects.count(),
        "tasks": repositories.tasks.count(),
    }


def _target(actor, user_id: int) -> User:
    require_admin(actor)
    user = repositories.users.get(user_id)
    if user is None:
        raise NotFound("User not found.")
    if user.id == actor.id:
        raise PermissionDenied("You cannot change your own account here.")
    return user


def set_active(actor, user_id: int, active: bool) -> User:
    """FR-22: deactivation ends the user's sessions (they are signed out on their next request), so a later
    reactivation does not bring them back."""
    user = _target(actor, user_id)
    with transaction():
        user.is_active_account = active
        if not active:
            repositories.users.end_sessions(user)
    return user


def set_admin(actor, user_id: int, is_admin: bool) -> User:
    user = _target(actor, user_id)
    with transaction():
        user.is_admin = is_admin
    return user
