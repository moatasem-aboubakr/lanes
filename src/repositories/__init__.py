"""REPOSITORY layer: the only code that talks to the database (bonus 1C).

Services call the repositories and run their writes inside ``transaction()``, the unit of
work. Repositories keep no state (every call uses the current application's session), so
one shared instance of each is enough.
"""
from .activity_repository import ActivityLogRepository, ActivityPage, NotificationRepository
from .base import (ConcurrentChangeError, DuplicateError, create_schema, dispose, drop_schema, flush, init_app, ping,
                   rollback, schema_sql, transaction)
from .project_repository import LabelRepository, MembershipRepository, ProjectRepository, StageRepository
from .task_repository import CommentRepository, SubtaskRepository, TaskCriteria, TaskRepository
from .user_repository import UserRepository

users = UserRepository()
projects = ProjectRepository()
memberships = MembershipRepository()
stages = StageRepository()
labels = LabelRepository()
tasks = TaskRepository()
subtasks = SubtaskRepository()
comments = CommentRepository()
activity_logs = ActivityLogRepository()
notifications = NotificationRepository()

__all__ = [
    "ActivityPage", "ConcurrentChangeError", "DuplicateError", "TaskCriteria", "create_schema", "dispose",
    "drop_schema", "flush", "init_app", "ping", "rollback", "schema_sql", "transaction", "users", "projects",
    "memberships", "stages", "labels", "tasks", "subtasks", "comments", "activity_logs", "notifications",
]
