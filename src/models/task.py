"""Task, Subtask and Comment entities."""
from datetime import date, timedelta

from flask import current_app

from extensions import db
from .base import TimestampMixin, utcnow

task_assignees = db.Table(
    "task_assignees",
    db.Column("task_id", db.Integer, db.ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True),
    db.Column("user_id", db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
)

task_labels = db.Table(
    "task_labels",
    db.Column("task_id", db.Integer, db.ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True),
    db.Column("label_id", db.Integer, db.ForeignKey("labels.id", ondelete="CASCADE"), primary_key=True),
)


class Priority:
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"

    ALL = [LOW, MEDIUM, HIGH, URGENT]
    WEIGHT = {URGENT: 0, HIGH: 1, MEDIUM: 2, LOW: 3}


ESTIMATE_CHOICES = (1, 2, 3, 5, 8, 13, 21)  # the story points a task can be estimated at (FR-23)


class Task(TimestampMixin, db.Model):
    __tablename__ = "tasks"
    # FR-10: a task code (WEB-12) is never given twice, which the database guarantees too.
    __table_args__ = (db.Index("uq_tasks_project_number", "project_id", "number", unique=True),)

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False, index=True)
    stage_id = db.Column(db.Integer, db.ForeignKey("stages.id"), nullable=False, index=True)
    number = db.Column(db.Integer, nullable=False)
    title = db.Column(db.String(140), nullable=False)
    description = db.Column(db.Text, default="")
    priority = db.Column(db.String(10), nullable=False, default=Priority.MEDIUM)
    due_date = db.Column(db.Date)
    estimate = db.Column(db.Integer)  # story points, one of ESTIMATE_CHOICES; None = no estimate (FR-23)
    position = db.Column(db.Integer, nullable=False, default=0)
    is_archived = db.Column(db.Boolean, nullable=False, default=False)
    completed_at = db.Column(db.DateTime)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    # Counts the changes to what the task form shows (see mark_changed), so a form opened before one of them
    # can no longer be saved over it.
    version = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    # The last change to the task itself (see touch), which the global search sorts by (FR-18). Unlike the
    # mixin's column it has no onupdate: renumbering the other cards of a column is no change to them.
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    project = db.relationship("Project", back_populates="tasks")
    stage = db.relationship("Stage", back_populates="tasks")
    created_by = db.relationship("User", foreign_keys=[created_by_id])
    assignees = db.relationship("User", secondary=task_assignees, order_by="User.name")
    labels = db.relationship("Label", secondary=task_labels, order_by="Label.name")
    subtasks = db.relationship("Subtask", back_populates="task", cascade="all, delete-orphan",
                               order_by="[Subtask.position, Subtask.id]")
    # Oldest first; of two comments posted at the same moment, the one saved first (databases return ties in any
    # order, PostgreSQL also differently from one query to the next).
    comments = db.relationship("Comment", back_populates="task", cascade="all, delete-orphan",
                               order_by="[Comment.created_at, Comment.id]")

    @property
    def code(self) -> str:
        return f"{self.project.key}-{self.number}"

    @property
    def is_done(self) -> bool:
        return bool(self.stage and self.stage.is_done)

    @property
    def due_status(self) -> str | None:
        """'overdue', 'soon', 'later', 'done' or None (no due date)."""
        if not self.due_date:
            return None
        if self.is_done:
            return "done"
        today = date.today()
        if self.due_date < today:
            return "overdue"
        window = current_app.config.get("DUE_SOON_DAYS", 2)
        if self.due_date <= today + timedelta(days=window):
            return "soon"
        return "later"

    @property
    def subtask_progress(self) -> tuple[int, int]:
        total = len(self.subtasks)
        return sum(1 for s in self.subtasks if s.is_done), total

    def mark_stage_change(self) -> None:
        self.completed_at = utcnow() if self.is_done else None

    def touch(self) -> None:
        """Record that the task changed now: its fields, stage, place, checklist or comments."""
        self.updated_at = utcnow()

    def mark_changed(self) -> None:
        """Record a change to what the task form shows: a field, the assignees, the labels, the stage or the
        archived state. A form opened before the change then refuses to save, so it cannot undo it unseen."""
        self.version += 1
        self.touch()

    def to_dict(self) -> dict:
        done, total = self.subtask_progress
        return {
            "id": self.id, "code": self.code, "title": self.title,
            "description": self.description or "", "priority": self.priority,
            "due_date": self.due_date.isoformat() if self.due_date else None,
            "due_status": self.due_status, "estimate": self.estimate, "stage_id": self.stage_id,
            "position": self.position, "assignees": [u.to_dict() for u in self.assignees],
            "labels": [lbl.to_dict() for lbl in self.labels],
            "subtasks": {"done": done, "total": total}, "comments": len(self.comments),
        }


class Subtask(db.Model):
    __tablename__ = "subtasks"

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("tasks.id"), nullable=False, index=True)
    title = db.Column(db.String(140), nullable=False)
    is_done = db.Column(db.Boolean, nullable=False, default=False)
    position = db.Column(db.Integer, nullable=False, default=0)

    task = db.relationship("Task", back_populates="subtasks")


class Comment(db.Model):
    __tablename__ = "comments"

    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("tasks.id"), nullable=False, index=True)
    author_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    edited_at = db.Column(db.DateTime)  # when its author last changed the text (FR-25); None = never edited

    task = db.relationship("Task", back_populates="comments")
    author = db.relationship("User")

    def edit(self, body: str) -> None:
        """Replace the text with the author's new ``body``, recording when (FR-25)."""
        self.body, self.edited_at = body, utcnow()
