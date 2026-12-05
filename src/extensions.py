"""The process-wide database handle (Singleton).

``db`` is created here without an app and bound to each application by the
factory (through ``repositories.init_app``), so models can import it without
circular imports. Only the repositories use it to reach the database.
Everything else an app needs (sign-in, CSRF protection, event bus, password
hasher) is created per application inside ``create_app``.
"""
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
