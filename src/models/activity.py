"""ActivityLog (project audit trail) and Notification entities."""
from extensions import db
from .base import utcnow


class ActivityLog(db.Model):
    __tablename__ = "activity_logs"

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False, index=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    action = db.Column(db.String(40), nullable=False, index=True)  # e.g. "task.moved"
    entity_type = db.Column(db.String(20), nullable=False)          # task / stage / member / project
    entity_id = db.Column(db.Integer)
    summary = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    project = db.relationship("Project", back_populates="activities")
    actor = db.relationship("User")

    @property
    def category(self) -> str:
        return self.action.split(".", 1)[0]


class Notification(db.Model):
    __tablename__ = "notifications"
    # The kinds of notification (FR-20), each of which a user can mute (FR-26). Opening Home creates the due-date
    # reminders (FR-14); the changes they report create the others.
    INVITED, ASSIGNED, MENTIONED, COMMENTED, DUE_SOON = "invited", "assigned", "mentioned", "commented", "due_soon"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id", ondelete="CASCADE"))
    task_id = db.Column(db.Integer, db.ForeignKey("tasks.id", ondelete="CASCADE"))
    kind = db.Column(db.String(20), nullable=False)  # one of the kinds above
    message = db.Column(db.String(255), nullable=False)
    is_read = db.Column(db.Boolean, nullable=False, default=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    # FR-14, which the database guarantees too: a user gets at most one due-date reminder per task, also when
    # two of their Home pages load at the same moment.
    __table_args__ = (
        db.Index("uq_notifications_one_reminder", user_id, task_id, unique=True,
                 sqlite_where=kind == DUE_SOON, postgresql_where=kind == DUE_SOON),
    )

    user = db.relationship("User", foreign_keys=[user_id], back_populates="notifications")
    actor = db.relationship("User", foreign_keys=[actor_id])
    project = db.relationship("Project")
    task = db.relationship("Task")
