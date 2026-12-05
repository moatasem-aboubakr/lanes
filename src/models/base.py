"""Small helpers shared by every model."""
from datetime import datetime, timezone

from extensions import db

MAX_INTEGER = 2**31 - 1  # the largest value of an Integer column (PostgreSQL "integer"), ids and positions included


def utcnow() -> datetime:
    """Naive UTC timestamp (SQLite has no timezone support)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class TimestampMixin:
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)
