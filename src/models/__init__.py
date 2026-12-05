"""MODEL layer — persistent domain entities (MVC: M).

Models describe data and relationships only. Business rules live in
``app.services``; HTTP handling lives in ``app.controllers``.
"""
from .activity import ActivityLog, Notification
from .base import MAX_INTEGER, utcnow
from .project import LABEL_COLORS, PROJECT_COLORS, Label, Membership, Project, Role, Stage
from .task import ESTIMATE_CHOICES, Comment, Priority, Subtask, Task, task_assignees, task_labels
from .user import AVATAR_COLORS, User

__all__ = [
    "ActivityLog", "Notification", "Label", "Membership", "Project", "Role", "Stage",
    "Comment", "Priority", "Subtask", "Task", "User", "task_assignees", "task_labels",
    "utcnow", "MAX_INTEGER", "AVATAR_COLORS", "PROJECT_COLORS", "LABEL_COLORS", "ESTIMATE_CHOICES",
]
