"""Observers that react to domain events (FR-17 activity log, FR-20 notifications) and the notification
preferences that decide which notifications are created (FR-26)."""
from datetime import date, timedelta

from flask import current_app

import repositories
from models import ActivityLog, Notification, Project, Task, User
from repositories import ActivityPage, transaction
from .events import DomainEvent, EventBus
from .formatting import short_date
from .parsing import parse_id

# The kinds of notification as the Profile page offers them, in the order of FR-20; each can be muted (FR-26).
NOTIFICATION_KINDS = {
    Notification.INVITED: "I am added to a project",
    Notification.ASSIGNED: "A task is assigned to me",
    Notification.MENTIONED: "Someone @mentions me",
    Notification.COMMENTED: "New comment on a task assigned to me",
    Notification.DUE_SOON: "A task assigned to me is due soon or overdue",
}

# ---------------------------------------------------------------- observers
QUIET_EVENTS = {"task.assigned"}  # already covered by the task.created / task.updated entry


def record_activity(event: DomainEvent) -> None:
    """Every domain event becomes an immutable activity-log row."""
    if event.name in QUIET_EVENTS:
        return
    repositories.activity_logs.add(ActivityLog(project=event.project, actor=event.actor, action=event.name,
                                               entity_type=event.entity_type, entity_id=event.entity_id,
                                               summary=event.summary[:255]))


def _notify(user: User, actor: User | None, kind: str, message: str, project: Project | None = None,
            task: Task | None = None) -> bool:
    """Create ``user``'s notification of ``kind`` unless they muted that kind (FR-26); True when it was created.

    Every notification is created here, due-date reminders included, so no feature creates a muted kind, while
    the activity log records every change all the same. A reminder is added only when the user has none about
    ``task`` yet, also when a concurrent request is adding it (FR-14).
    """
    if not user.wants_notification(kind):
        return False
    message = message[:255]
    if kind == Notification.DUE_SOON:
        return repositories.notifications.add_due_reminder(user, task, message)
    repositories.notifications.add(Notification(user=user, actor=actor, kind=kind, message=message,
                                                project=project, task=task))
    return True


def notify_assigned(event: DomainEvent) -> None:
    task = event.data["task"]
    for user in event.data["users"]:
        _notify(user, event.actor, Notification.ASSIGNED,
                f"{event.actor.name} assigned you to {task.code} “{task.title}”", event.project, task)


def notify_mentioned(event: DomainEvent) -> None:
    """The members a comment mentions; for an edited comment, those that only its new text mentions (FR-25)."""
    task = event.data["task"]
    for user in event.data["mentioned"]:
        _notify(user, event.actor, Notification.MENTIONED,
                f"{event.actor.name} mentioned you on {task.code}", event.project, task)


def notify_comment(event: DomainEvent) -> None:
    """A new comment (FR-16): the members it mentions, then the task's assignees other than its author and those
    members, so nobody hears of one comment twice."""
    task = event.data["task"]
    mentioned = event.data["mentioned"]
    notify_mentioned(event)
    for user in task.assignees:
        if user.id != event.actor.id and user not in mentioned:
            _notify(user, event.actor, Notification.COMMENTED,
                    f"{event.actor.name} commented on {task.code}", event.project, task)


def notify_added(event: DomainEvent) -> None:
    user = event.data["user"]
    _notify(user, event.actor, Notification.INVITED, f"{event.actor.name} added you to {event.project.name}",
            event.project)


def register_observers(bus: EventBus) -> None:
    """Subscribe the activity logger and the notifiers to an application's bus (called by create_app)."""
    bus.subscribe("*", record_activity)
    bus.subscribe("task.assigned", notify_assigned)
    bus.subscribe("comment.created", notify_comment)
    bus.subscribe("comment.edited", notify_mentioned)
    bus.subscribe("member.added", notify_added)


# ---------------------------------------------------------------- queries
def project_activity(project: Project, category: str = "", actor_id=None, page: int = 1) -> ActivityPage:
    """Page ``page`` of the project's activity log (the last page when there are fewer), optionally narrowed to
    a category and to the actor ``actor_id`` (an id, or its text from the URL; anything else is ignored)."""
    size = current_app.config.get("ACTIVITY_PAGE_SIZE", 30)
    return repositories.activity_logs.page_for(project, category, parse_id(actor_id), page, size)


def activity_people(project: Project) -> dict[str, list[User]]:
    """Whom the Activity tab's person filter offers (FR-17): the current members, and as "former" the people
    who left or were removed but whose entries the log keeps (FR-05)."""
    former = [user for user in repositories.activity_logs.actors(project) if project.membership_for(user) is None]
    return {"current": project.members, "former": former}


def recent_for_user(user, limit: int = 8) -> list[ActivityLog]:
    return repositories.activity_logs.recent_for(user, limit)


def notifications_for(user, unread_only: bool = False, limit: int = 50) -> list[Notification]:
    return repositories.notifications.for_user(user, unread_only, limit)


def unread_count(user) -> int:
    return repositories.notifications.unread_count(user)


def mark_read(user, notification_id=None) -> None:
    """Mark ``user``'s unread notifications as read: all of them, or the one ``notification_id`` names (an id, or
    its text from the form). A value that is no id names no notification, so it marks nothing."""
    if notification_id is None:
        target = None
    else:
        target = parse_id(notification_id)
        if target is None:
            return
    with transaction():
        repositories.notifications.mark_read(user, target)


def generate_due_reminders(user) -> int:
    """Remind ``user`` of each open task assigned to them that is overdue or due soon, at most once per task
    (FR-14) and not at all when they muted these reminders (FR-26), and return how many reminders this call
    created.

    Called lazily when the user opens their dashboard, so no scheduler is needed. Two Home pages loading at the
    same moment may both find a reminder missing; only the first one adds it.
    """
    today = date.today()
    due_by = today + timedelta(days=current_app.config.get("DUE_SOON_DAYS", 2))
    reminded = repositories.notifications.task_ids(user, Notification.DUE_SOON)
    tasks = [task for task in repositories.tasks.due_for_reminder(user, due_by) if task.id not in reminded]
    if not tasks:
        return 0
    with transaction():
        added = [_notify(user, None, Notification.DUE_SOON, _reminder_message(task, today), task.project, task)
                 for task in tasks]
    return sum(added)


def _reminder_message(task: Task, today: date) -> str:
    when = "is overdue" if task.due_date < today else (
        "is due today" if task.due_date == today else f"is due {short_date(task.due_date)}")
    return f"{task.code} “{task.title}” {when}"


# ---------------------------------------------------------------- preferences
def set_notification_preferences(user: User, received) -> None:
    """Save which kinds of notification ``user`` receives (FR-26): the kinds in ``received``, the boxes left ticked
    on the Profile page, and every other kind is muted. A value that is no kind is not saved, and receiving every
    kind mutes nothing, as for a new account."""
    received = set(received or ())
    muted = [kind for kind in NOTIFICATION_KINDS if kind not in received]
    with transaction():
        user.muted_notifications = muted or None
