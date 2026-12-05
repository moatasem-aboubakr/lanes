"""Project, Membership, Stage and Label entities."""
from extensions import db
from .base import TimestampMixin, utcnow

PROJECT_COLORS = ["#0f7a80", "#3567c9", "#2f8a5b", "#b07a10", "#c0462f", "#9b4a8e", "#5b6870", "#6a55c2"]
LABEL_COLORS = ["#5b6870", "#3567c9", "#2f8a5b", "#b07a10", "#c0462f", "#9b4a8e", "#0f7a80", "#6a55c2"]


class Role:
    """Project roles, ordered from least to most privileged."""
    VIEWER = "viewer"
    MEMBER = "member"
    ADMIN = "admin"
    OWNER = "owner"

    ORDER = [VIEWER, MEMBER, ADMIN, OWNER]
    ASSIGNABLE = [VIEWER, MEMBER, ADMIN]  # owner is never handed out through the UI

    @classmethod
    def rank(cls, role: str) -> int:
        return cls.ORDER.index(role) if role in cls.ORDER else -1


class Project(TimestampMixin, db.Model):
    __tablename__ = "projects"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    key = db.Column(db.String(6), nullable=False)  # short code shown on task ids, e.g. WEB-12
    description = db.Column(db.Text, default="")
    color = db.Column(db.String(7), nullable=False, default=PROJECT_COLORS[0])
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    is_archived = db.Column(db.Boolean, nullable=False, default=False)
    task_counter = db.Column(db.Integer, nullable=False, default=0)

    owner = db.relationship("User")
    # In the order the members joined: databases return rows in any order otherwise (PostgreSQL also differently
    # from one query to the next), and lists such as the assignees in an activity entry follow this one.
    memberships = db.relationship("Membership", back_populates="project", cascade="all, delete-orphan",
                                  order_by="Membership.id")
    stages = db.relationship("Stage", back_populates="project", cascade="all, delete-orphan",
                             order_by="Stage.position")
    labels = db.relationship("Label", back_populates="project", cascade="all, delete-orphan",
                             order_by="Label.name")
    tasks = db.relationship("Task", back_populates="project", cascade="all, delete-orphan")
    activities = db.relationship("ActivityLog", back_populates="project", cascade="all, delete-orphan")

    @property
    def members(self):
        return [m.user for m in sorted(self.memberships, key=lambda m: (-Role.rank(m.role), m.user.name))]

    def membership_for(self, user):
        if user is None or not getattr(user, "id", None):
            return None
        return next((m for m in self.memberships if m.user_id == user.id), None)

    def next_task_number(self) -> int:
        self.task_counter = (self.task_counter or 0) + 1
        return self.task_counter

    def __repr__(self) -> str:
        return f"<Project {self.key}>"


class Membership(db.Model):
    __tablename__ = "memberships"
    __table_args__ = (db.UniqueConstraint("project_id", "user_id", name="uq_membership"),)

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    role = db.Column(db.String(10), nullable=False, default=Role.MEMBER)
    joined_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    project = db.relationship("Project", back_populates="memberships")
    user = db.relationship("User", back_populates="memberships")


class Stage(db.Model):
    """A Kanban column. ``is_done`` marks the stage that counts as completed."""
    __tablename__ = "stages"

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False, index=True)
    name = db.Column(db.String(40), nullable=False)
    position = db.Column(db.Integer, nullable=False, default=0)
    wip_limit = db.Column(db.Integer)  # None = unlimited
    is_done = db.Column(db.Boolean, nullable=False, default=False)
    # FR-07, which the database guarantees too: stage names are unique within a project (ignoring case),
    # and at most one stage of a project is the done stage.
    __table_args__ = (
        db.Index("uq_stages_project_name", project_id, db.func.lower(name), unique=True),
        db.Index("uq_stages_one_done", project_id, unique=True,
                 sqlite_where=is_done.is_(True), postgresql_where=is_done.is_(True)),
    )

    project = db.relationship("Project", back_populates="stages")
    tasks = db.relationship("Task", back_populates="stage", order_by="Task.position")

    @property
    def active_tasks(self):
        return [t for t in self.tasks if not t.is_archived]

    @property
    def points(self) -> int:
        """The story points of the active tasks, which the column header totals (FR-23)."""
        return sum(t.estimate or 0 for t in self.active_tasks)

    @property
    def is_over_limit(self) -> bool:
        return self.wip_limit is not None and len(self.active_tasks) > self.wip_limit

    @property
    def is_at_limit(self) -> bool:
        return self.wip_limit is not None and len(self.active_tasks) >= self.wip_limit


class Label(db.Model):
    __tablename__ = "labels"
    __table_args__ = (db.UniqueConstraint("project_id", "name", name="uq_label_name"),)

    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False, index=True)
    name = db.Column(db.String(24), nullable=False)
    color = db.Column(db.String(7), nullable=False, default=LABEL_COLORS[0])

    project = db.relationship("Project", back_populates="labels")

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "color": self.color}
