"""User account entity."""
import time

from flask_login import UserMixin

from extensions import db
from .base import TimestampMixin, utcnow

AVATAR_COLORS = ["#0f7a80", "#3567c9", "#2f8a5b", "#b07a10", "#c0462f", "#9b4a8e", "#5b6870", "#6a55c2"]


class User(UserMixin, TimestampMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)  # written by auth_service's PasswordHasher
    avatar_color = db.Column(db.String(7), nullable=False, default=AVATAR_COLORS[1])
    is_admin = db.Column(db.Boolean, nullable=False, default=False)
    is_active_account = db.Column(db.Boolean, nullable=False, default=True)
    last_login_at = db.Column(db.DateTime)
    failed_login_count = db.Column(db.Integer, nullable=False, default=0)
    locked_until = db.Column(db.DateTime)
    # Part of every session and remember-me cookie (see new_session_id): a new number ends all of them at once.
    session_version = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    # The kinds of notification (Notification.kind) the user switched off on their Profile page (FR-26); None (SQL
    # NULL) mutes nothing. A new list replaces the old one, which is how a JSON column notices the change.
    muted_notifications = db.Column(db.JSON(none_as_null=True))

    memberships = db.relationship("Membership", back_populates="user", cascade="all, delete-orphan")
    notifications = db.relationship("Notification", foreign_keys="Notification.user_id", back_populates="user",
                                    cascade="all, delete-orphan")

    # Flask-Login reads this to refuse deactivated accounts.
    @property
    def is_active(self) -> bool:  # type: ignore[override]
        return bool(self.is_active_account)

    def get_id(self) -> str:
        """"<user id>:<session version>": the user as their current sessions know them (UserMixin also compares
        users by it)."""
        return f"{self.id}:{self.session_version}"

    def new_session_id(self) -> str:
        """The id Flask-Login keeps in the session and the remember-me cookie of a sign-in starting now (it is the
        login manager's id_attribute): get_id() and the time of the sign-in in seconds since the epoch, so the server
        can end the sign-in after its lifetime whatever cookie a browser still sends (FR-02)."""
        return f"{self.get_id()}:{int(time.time())}"

    @property
    def initials(self) -> str:
        parts = [p for p in self.name.split() if p]
        if not parts:
            return "?"
        if len(parts) == 1:
            return parts[0][:2].upper()
        return (parts[0][0] + parts[-1][0]).upper()

    @property
    def first_name(self) -> str:
        return self.name.split()[0] if self.name else ""

    def touch_login(self) -> None:
        self.last_login_at = utcnow()

    def wants_notification(self, kind: str) -> bool:
        """Whether the user receives notifications of ``kind``: every kind they have not muted (FR-26)."""
        return kind not in (self.muted_notifications or ())

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "email": self.email,
                "initials": self.initials, "color": self.avatar_color}

    def __repr__(self) -> str:
        return f"<User {self.email}>"
