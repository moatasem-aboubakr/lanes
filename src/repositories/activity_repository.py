"""Data access for the activity log and for notifications."""
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import selectinload

from extensions import db
from models import ActivityLog, Membership, Notification, Project, Task, User
from .base import BaseRepository, escape_like, id_equals


@dataclass(frozen=True)
class ActivityPage:
    """One page of a project's activity log and what the pager shows; it holds no query to load other pages."""

    items: list[ActivityLog]
    page: int
    pages: int
    total: int
    prev_num: int | None
    next_num: int | None

    @property
    def has_prev(self) -> bool:
        return self.prev_num is not None

    @property
    def has_next(self) -> bool:
        return self.next_num is not None


class ActivityLogRepository(BaseRepository[ActivityLog]):
    model = ActivityLog

    def page_for(self, project: Project, category: str, actor_id: int | None, page: int,
                 per_page: int) -> ActivityPage:
        """Page ``page`` of ``project``'s log, newest first; ``category`` ("task", ...) and ``actor_id`` narrow it.

        A page before the first or after the last one is the first or the last page, so its offset is never
        larger than the log (a bigger one would overflow the database's integers).
        """
        query = select(ActivityLog).where(ActivityLog.project_id == project.id)
        if category:
            query = query.where(ActivityLog.action.like(f"{escape_like(category)}.%", escape="\\"))
        if actor_id is not None:
            query = query.where(id_equals(ActivityLog.actor_id, actor_id))
        total = db.session.scalar(select(func.count()).select_from(query.subquery()))
        pages = -(-total // per_page)  # rounded up
        page = min(max(page, 1), max(pages, 1))
        items = db.session.scalars(query.order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc())
                                   .offset((page - 1) * per_page).limit(per_page)
                                   .options(selectinload(ActivityLog.actor)))
        return ActivityPage(list(items), page, pages, total, page - 1 if page > 1 else None,
                            page + 1 if page < pages else None)

    def recent_for(self, user: User, limit: int) -> list[ActivityLog]:
        """The latest events in every project ``user`` belongs to, with their actor and project."""
        their_projects = select(Membership.project_id).where(Membership.user_id == user.id)
        query = (select(ActivityLog).where(ActivityLog.project_id.in_(their_projects))
                 .order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc()).limit(limit)
                 .options(selectinload(ActivityLog.actor), selectinload(ActivityLog.project)))
        return list(db.session.scalars(query))

    def created_since(self, project: Project, since: datetime) -> list[datetime]:
        """When each of ``project``'s events from ``since`` on happened."""
        query = select(ActivityLog.created_at).where(ActivityLog.project_id == project.id,
                                                     ActivityLog.created_at >= since)
        return list(db.session.scalars(query))

    def actors(self, project: Project) -> list[User]:
        """Everyone with an entry in ``project``'s log, whether they are still a member or not, by name."""
        their_entries = select(ActivityLog.actor_id).where(ActivityLog.project_id == project.id)
        return list(db.session.scalars(select(User).where(User.id.in_(their_entries)).order_by(User.name, User.id)))


class NotificationRepository(BaseRepository[Notification]):
    model = Notification

    def for_user(self, user: User, unread_only: bool, limit: int) -> list[Notification]:
        """``user``'s newest notifications, with the actor, project and task they mention."""
        query = select(Notification).where(Notification.user_id == user.id)
        if unread_only:
            query = query.where(Notification.is_read.is_(False))
        query = (query.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit)
                 .options(selectinload(Notification.actor), selectinload(Notification.project),
                          selectinload(Notification.task)))
        return list(db.session.scalars(query))

    def unread_count(self, user: User) -> int:
        return db.session.scalar(select(func.count()).select_from(Notification)
                                 .where(Notification.user_id == user.id, Notification.is_read.is_(False)))

    def mark_read(self, user: User, notification_id: int | None = None) -> None:
        """Mark ``user``'s unread notifications as read: every one, or only ``notification_id``."""
        query = update(Notification).where(Notification.user_id == user.id, Notification.is_read.is_(False))
        if notification_id is not None:
            query = query.where(id_equals(Notification.id, notification_id))
        db.session.execute(query.values(is_read=True))

    def task_ids(self, user: User, kind: str) -> set[int]:
        """The tasks ``user`` already has a notification of this ``kind`` about."""
        query = select(Notification.task_id).where(Notification.user_id == user.id, Notification.kind == kind)
        return set(db.session.scalars(query))

    def add_due_reminder(self, user: User, task: Task, message: str) -> bool:
        """Add ``user``'s due-date reminder about ``task`` unless they have one; True when this call added it.

        A single INSERT ... ON CONFLICT DO NOTHING: when a concurrent request (another tab opening Home) adds
        the same reminder first, the index uq_notifications_one_reminder makes this insert add nothing, rather
        than a second reminder or an error. It names no conflict target, so it still works on a database where
        that index could not be created yet (see create_schema).
        """
        dialect = sqlite if db.engine.dialect.name == "sqlite" else postgresql
        statement = (dialect.insert(Notification)
                     .values(user_id=user.id, project_id=task.project_id, task_id=task.id,
                             kind=Notification.DUE_SOON, message=message)
                     .on_conflict_do_nothing()
                     .returning(Notification.id))
        return db.session.scalar(statement) is not None
