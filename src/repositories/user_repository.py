"""Data access for user accounts."""
from datetime import datetime

from sqlalchemy import ColumnElement, func, or_, select, update

from extensions import db
from models import User
from .base import BaseRepository, contains


def _unlocked(now: datetime) -> ColumnElement[bool]:
    """The account is not locked at ``now``."""
    return or_(User.locked_until.is_(None), User.locked_until <= now)


class UserRepository(BaseRepository[User]):
    model = User

    def get_by_email(self, email: str) -> User | None:
        """The user with this (already normalised) e-mail address, or None."""
        return db.session.scalar(select(User).where(User.email == email))

    def search(self, text: str) -> list[User]:
        """Every user, oldest account first; with ``text``, those whose name or e-mail contains it."""
        query = select(User).order_by(User.created_at, User.id)
        if text:
            query = query.where(or_(contains(User.name, text), contains(User.email, text)))
        return list(db.session.scalars(query))

    def count_active(self) -> int:
        """How many accounts are not deactivated."""
        return db.session.scalar(select(func.count()).select_from(User).where(User.is_active_account.is_(True)))

    def claim_password_attempt(self, user: User, now: datetime) -> int | None:
        """Count one more password attempt for ``user``, unless the account is locked at ``now``.

        A single UPDATE in the database, so concurrent attempts never overwrite each other's count: each
        gets its own number since the last correct password or lock (1, 2, ...). None when the account is locked.
        """
        return db.session.scalar(update(User).where(User.id == user.id, _unlocked(now))
                                 .values(failed_login_count=User.failed_login_count + 1)
                                 .returning(User.failed_login_count)
                                 .execution_options(synchronize_session=False))

    def lock(self, user: User, until: datetime) -> None:
        """Lock the account until ``until`` and count the attempts afresh after it (UC-03)."""
        db.session.execute(update(User).where(User.id == user.id)
                           .values(failed_login_count=0, locked_until=until)
                           .execution_options(synchronize_session=False))

    def restart_password_attempts(self, user: User, now: datetime) -> bool:
        """Count the attempts afresh after a correct password; False when the account is locked at ``now``."""
        result = db.session.execute(update(User).where(User.id == user.id, _unlocked(now))
                                    .values(failed_login_count=0, locked_until=None)
                                    .execution_options(synchronize_session=False))
        return result.rowcount == 1

    def end_sessions(self, user: User) -> None:
        """Give ``user`` a new session version, so every session and remember-me cookie they hold stops working.

        The database computes the new number when the unit of work writes it, so concurrent changes never
        produce the same version.
        """
        user.session_version = User.session_version + 1
